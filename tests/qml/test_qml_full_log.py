"""«Share full log file» of the Material 3 GUI (BR-95): the log with the user's data as they are, for a developer he
trusts, shared only after a consent given that time.

The expected values are literals of the brief and of the approved plan (the row and its condition, the two buttons
and their places, the name of the file, the order consent - read - file - share) or fixtures written here; none is
read from the code under test.

- scenes (TestTheRow, TestTheNameOfTheRow, TestTheConsent, TestAnAcceptedRun, TestACollectionThatFails,
  TestTheShareButtonIsArmedLate, TestAClosingWindowTakesNoConsent, TestTheWindowsLife, TestBelowAndroid10,
  TestTheWindowsLayout; and TestTheLightningRows, BR-192, which uses the same scene for the Lightning rows of the tab):
  a subprocess (offscreen platform, Material style, Roboto) with the PRODUCT's controller: QEAppController built by
  its own __init__ over a real QEConfig, in a real QQmlApplicationEngine that loads a root file as the product loads
  its own, on a COPY of the Material 3 QML whose `main.qml` is the scene (the real SettingsTab, the window of a
  message as the product's root file declares it). Stand-ins, all of them: QEDaemon.instance (only `walletLoaded`);
  the plugins (none); a subclass of the controller that overrides `isAndroid` (the answer the cell gives),
  `bindIntent` (nothing), `haptic` (nothing) and `doShare` (a recorder); the two Android calls `_save_chunks_to_downloads` and
  `_share_file` (recorders); `systemSdkVersion` (the number the cell gives); for the two cells of a collection that
  fails or finds no log, the answer of `read_recent_logs` (an error, or no text).
  «Nothing read» is counted where Python opens files: an audit hook counts the opens (`open`) and the listings
  (`os.listdir`, `os.scandir`, `glob`) that Python code makes under the log directory. A reader that does not go
  through them (a file read by Qt, by another process) is not counted; the product's readers of the log are Python's
  `open` and `glob`. The accepted run is the live control of the counter.
  NOT measured here, only on the device: the way of Android's back gesture through the root file (`main.qml`,
  onClosing); the cells call what that handler calls, `doClose()` of the top window.
- TestNothingThatCanSpendIsLogged: the log captured (root logger, DEBUG, the product's Qt message handler included)
  while the real code creates, restores, unlocks, starts Lightning, sweeps, imports and exports keys, changes a
  password and takes a LNURL withdrawal.
- TestWritersOfSecrets: linters (they read product files as text, and say so).
"""
import ast
import asyncio
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock

from electrum import SimpleConfig
from electrum.logging import get_logger
from electrum.plugin import Plugins

from .. import ElectrumTestCase
from . import test_qml_icons as icon_cells
from .test_qml_share_log import (GOLDEN_OLDER_LOG, GOLDEN_NEWER_LOG, GOLDEN_PART_1, HEADER, SEPARATOR,
                                 GOLDEN_NODE_A)

ROOT = icon_cells.ROOT
M3 = icon_cells.M3
ICONS = icon_cells.ICONS

ROW = 'Share full log file'
ROW_ABOVE = 'Share log file'
SWITCH = 'Write a log file, to send it to the developers if something goes wrong'
CONSENT_TEXT = (
    'The file will contain the log without the replacements that "Share log file" makes. It shows your addresses, '
    'transactions and amounts, nodes and channels, invoices with their descriptions, links you opened, the names of '
    'your wallets, the servers you connect to and the model of your phone. Whoever gets the file can see your '
    'payments and balances. Share it only with a developer you trust. Platurum uploads nothing by itself: the system '
    '"Share" window opens, and you choose who gets the file. On Android 10 and later a copy also stays in Downloads '
    'until you delete it.')

# the Russian of the brief (the row) and of the catalogue (the text of the window, read by a second reader)
ROW_RU = 'Поделиться полным журналом'
CONSENT_TEXT_RU = (
    'Файл будет содержать журнал без замен, которые делает пункт «Поделиться файлом журнала». В нём видны ваши '
    'адреса, транзакции и суммы, узлы и каналы, счета с описаниями, ссылки, которые вы открывали, названия ваших '
    'кошельков, серверы, к которым вы подключаетесь, и модель вашего телефона. Тот, кто получит файл, сможет '
    'увидеть ваши платежи и балансы. Делитесь им только с разработчиком, которому доверяете. Platurum сам ничего '
    'никуда не отправляет: откроется системное окно «Поделиться», и получателя файла выберете вы. На Android 10 и '
    'новее копия также остаётся в папке «Загрузки», пока вы её не удалите.')

_SCENE = r"""
import QtQuick
import QtQuick.Controls
import QtQuick.Controls.Material
import QtQuick.Layouts
import QtTest

import "controls"

ApplicationWindow {
    id: app
    width: SCENE_WIDTH
    height: SCENE_HEIGHT
    visible: true
    color: m3.surface
    property int statusBarHeight: 24
    property int navigationBarHeight: 48
    property var activeDialogs: []
    property QtObject m3: M3Theme {}
    property Item keyboardFreeZone: Item { parent: app.contentItem; anchors.fill: parent; property string state: 'hidden' }
    Material.theme: m3.dark ? Material.Dark : Material.Light
    Material.foreground: m3.surfaceOn

    // as the product's root file declares it (components_m3/main.qml)
    property alias messageDialog: _messageDialog
    Component {
        id: _messageDialog
        MessageDialog {
            onClosed: destroy()
        }
    }

    SettingsTab { id: tab; anchors.fill: parent }

    TestCase { id: tc; when: false; name: 'gestures' }

    function _box(item) {
        var p = item.mapToItem(null, 0, 0)
        return [p.x, p.y, item.width, item.height]
    }
    function _find(item, headline) {
        if (item.headline !== undefined && item.headline === headline)
            return item
        var kids = item.children || []
        for (var i = 0; i < kids.length; i++) {
            var found = _find(kids[i], headline)
            if (found)
                return found
        }
        if (item.contentItem && item.contentItem !== item && kids.indexOf(item.contentItem) < 0)
            return _find(item.contentItem, headline)
        return null
    }
    function _texts(item, acc) {
        if (!item || !item.visible)
            return acc
        if (item.lineCount !== undefined && item.truncated !== undefined) {
            if (item.text !== '')
                acc.push({ text: item.text, box: _box(item), truncated: item.truncated, lines: item.lineCount })
            return acc
        }
        var kids = item.children || []
        for (var i = 0; i < kids.length; i++)
            _texts(kids[i], acc)
        if (item.contentItem && item.contentItem !== item && kids.indexOf(item.contentItem) < 0)
            _texts(item.contentItem, acc)
        return acc
    }
    function _flickableOf(item) {
        for (var p = item.parent; p; p = p.parent)
            if (p.contentY !== undefined && p.contentHeight !== undefined)
                return p
        return null
    }
    // brings a row of the tab into the window, as a finger scrolling the tab would
    function _reveal(row) {
        var flick = _flickableOf(row)
        var y = row.mapToItem(flick.contentItem, 0, 0).y
        flick.contentY = Math.max(0, Math.min(y - 100, flick.contentHeight - flick.height))
        tc.wait(50)
    }
    function _tap(x, y) {
        var target = app.contentItem
        var s = tc.touchEvent(target)
        s.press(0, target, x, y); s.commit()
        tc.wait(30)
        s = tc.touchEvent(target); s.release(0, target, x, y); s.commit()
        tc.wait(450)
    }
    function _top() { return activeDialogs.length > 0 ? activeDialogs[activeDialogs.length - 1] : null }
    function _named(item, name) {
        if (!item)
            return null
        if (item.objectName === name)
            return item
        var kids = item.children || []
        for (var i = 0; i < kids.length; i++) {
            var found = _named(kids[i], name)
            if (found)
                return found
        }
        return null
    }

    // the name of a row as the row shows it: its own text item (the row's `headline` is what it was asked to show)
    function rowHeadline(headline) {
        var row = _find(tab, headline)
        if (!row)
            return JSON.stringify({ found: false })
        _reveal(row)
        return JSON.stringify({ found: true, maxLines: row.headlineMaxLines, height: row.height,
                                texts: _texts(row.contentItem, []) })
    }

    // where the buttons of the window on top are, once it is fully open: kept for tapRowThen()
    property var places: ({})
    function placesOfButtons() {
        var d = _top()
        var out = {}
        for (var i = 0; i < d.buttons.length; i++) {
            var b = d.buttons[i]
            var p = b.mapToItem(null, b.width / 2, b.height / 2)
            out[b.objectName] = [p.x, p.y]
        }
        places = out
        return JSON.stringify(out)
    }
    function _button(name) {
        var b = _named(app.Overlay.overlay, name)
        return b ? { enabled: b.enabled, box: _box(b), color: '' + b.contentItem.color } : null
    }
    // A tap on the row and then, `gap` ms after the finger left the row, a tap where the button `name` of the
    // window is once it is open (placesOfButtons) - whatever is there at that moment. gap 'opened': the second tap
    // comes the moment the window has opened. Between the two taps there is no other wait (the wait of _tap, long
    // enough for the window to open, is NOT made after the first). hold: the second finger stays down until the
    // share button is enabled, and a little longer.
    // Says what was there at the second tap: how long after the first it came, whether the window had opened,
    // the button `name` (enabled, its box, the colour of its label).
    function tapRowThen(headline, gap, name, hold) {
        var row = _find(tab, headline)
        _reveal(row)
        var p = row.mapToItem(null, row.width / 2, row.height / 2)
        var q = places[name]
        var target = app.contentItem
        var s = tc.touchEvent(target)
        s.press(0, target, p.x, p.y); s.commit()
        tc.wait(30)
        s = tc.touchEvent(target); s.release(0, target, p.x, p.y); s.commit()
        var t0 = Date.now()
        if (gap === 'opened') {
            for (var i = 0; i < 2000 && !_top(); i++)
                tc.wait(2)
        } else {
            tc.wait(gap)
        }
        var out = { after: Date.now() - t0, opened: _top() !== null, button: _button(name), place: q, held: 0 }
        s = tc.touchEvent(target); s.press(0, target, q[0], q[1]); s.commit()
        tc.wait(30)
        if (hold) {
            var share = _named(app.Overlay.overlay, 'fullLogConsentShare')
            for (var n = 0; n < 1000 && share && !share.enabled; n++)
                tc.wait(10)
            tc.wait(100)
            out.held = Date.now() - t0
            out.enabledAtRelease = share ? share.enabled : null
        }
        s = tc.touchEvent(target); s.release(0, target, q[0], q[1]); s.commit()
        tc.wait(450)
        return JSON.stringify(out)
    }
    // A tap on the row, then nothing: when the window opened and when its share button became enabled (ms after the
    // finger left the row), and how the button looked before and after
    function armingOfShare(headline) {
        var row = _find(tab, headline)
        _reveal(row)
        var p = row.mapToItem(null, row.width / 2, row.height / 2)
        var target = app.contentItem
        var s = tc.touchEvent(target)
        s.press(0, target, p.x, p.y); s.commit()
        tc.wait(30)
        s = tc.touchEvent(target); s.release(0, target, p.x, p.y); s.commit()
        var t0 = Date.now()
        var out = { opened: null, armed: null, delay: null, before: null, after: null,
                    disabled: '' + Qt.rgba(m3.surfaceOn.r, m3.surfaceOn.g, m3.surfaceOn.b, 0.38),
                    primary: '' + m3.primary }
        for (var i = 0; i < 5000 && out.armed === null; i++) {
            tc.wait(2)
            var b = _button('fullLogConsentShare')
            if (out.opened === null && _top()) {
                out.opened = Date.now() - t0
                out.before = b
                out.delay = _top().armingDelay
            }
            if (b && b.enabled)
                out.armed = Date.now() - t0
        }
        out.after = _button('fullLogConsentShare')
        return JSON.stringify(out)
    }
    // A tap on the row; the window is left open until `when` ('armed': until its share button is enabled, and a
    // little longer; a number: that many ms after it has opened); then it is dismissed by `how` ('outside': a
    // finger on the scrim above the window; 'escape': the key; 'none': it is NOT dismissed, the control), and `gap`
    // ms after that finger has left (after the key) a finger taps where the share button is - whatever is there at
    // that moment. Between the dismissal and the tap there is no other wait.
    // Says what was there: the share button before the dismissal and at the second tap (null: no such button on
    // screen any more), whether the window was still shown and whether it was open at that tap, and the times
    // (ms since the window opened: of the dismissal, of the tap; ms since the dismissal: of the tap).
    function dismissThenTapShare(headline, when, how, gap) {
        var row = _find(tab, headline)
        _reveal(row)
        var p = row.mapToItem(null, row.width / 2, row.height / 2)
        var target = app.contentItem
        var s = tc.touchEvent(target)
        s.press(0, target, p.x, p.y); s.commit()
        tc.wait(30)
        s = tc.touchEvent(target); s.release(0, target, p.x, p.y); s.commit()
        for (var i = 0; i < 2000 && !_top(); i++)
            tc.wait(2)
        var t0 = Date.now()
        var d = _top()
        var share = _named(app.Overlay.overlay, 'fullLogConsentShare')
        if (when === 'armed') {
            for (var n = 0; n < 500 && !share.enabled; n++)
                tc.wait(10)
            tc.wait(100)
        } else {
            while (Date.now() - t0 < when)
                tc.wait(2)
        }
        var q = share.mapToItem(null, share.width / 2, share.height / 2)
        var box = _box(d.background)
        var out = { before: _button('fullLogConsentShare'), dismissedAt: Date.now() - t0,
                    disabled: '' + Qt.rgba(m3.surfaceOn.r, m3.surfaceOn.g, m3.surfaceOn.b, 0.38),
                    primary: '' + m3.primary }
        if (how === 'outside') {
            var x = box[0] + box[2] / 2, y = Math.max(2, box[1] / 2)
            s = tc.touchEvent(target); s.press(0, target, x, y); s.commit()
            tc.wait(10)
            s = tc.touchEvent(target); s.release(0, target, x, y); s.commit()
        } else if (how === 'escape') {
            tc.keyClick(Qt.Key_Escape)
        }
        var t1 = Date.now()
        while (Date.now() - t1 < gap)
            tc.wait(2)
        out.tappedAt = Date.now() - t0
        out.gap = Date.now() - t1
        out.button = _button('fullLogConsentShare')
        out.shown = out.button !== null && d.visible
        out.opened = out.button !== null && d.opened
        s = tc.touchEvent(target); s.press(0, target, q.x, q.y); s.commit()
        tc.wait(15)
        s = tc.touchEvent(target); s.release(0, target, q.x, q.y); s.commit()
        tc.wait(450)
        return JSON.stringify(out)
    }

    // the three rows about the log file: found, shown, their height and the order of their places
    function rows(headlines) {
        var out = []
        var names = JSON.parse(headlines)
        for (var i = 0; i < names.length; i++) {
            var row = _find(tab, names[i])
            out.push(row ? { headline: names[i], visible: row.visible, height: row.height,
                             y: row.mapToItem(_flickableOf(row).contentItem, 0, 0).y, icon: '' + row.leadingIconName,
                             leftPadding: row.leftPadding }
                         : { headline: names[i], visible: null })
        }
        return JSON.stringify(out)
    }
    // the rows of the group under the section header `title` of the tab, in their order: the name, shown or not, the
    // left padding; the group's children without a name (not rows) are left out
    function sectionRows(title) {
        var header = _header(tab, title)
        var kids = header.parent.children
        var group = null
        for (var i = kids.indexOf(header) + 1; i < kids.length && !group; i++)
            if (kids[i].rows !== undefined)
                group = kids[i]
        var out = []
        for (var j = 0; j < group.rows.length; j++) {
            var row = group.rows[j]
            if (row.headline !== undefined)
                out.push({ headline: row.headline, visible: row.visible, leftPadding: row.leftPadding })
        }
        return JSON.stringify(out)
    }
    function _header(item, title) {
        if (item.role === 'titleSmall' && item.text === title)
            return item
        var kids = item.children || []
        for (var i = 0; i < kids.length; i++) {
            var found = _header(kids[i], title)
            if (found)
                return found
        }
        if (item.contentItem && item.contentItem !== item && kids.indexOf(item.contentItem) < 0)
            return _header(item.contentItem, title)
        return null
    }
    function tapRow(headline) {
        var row = _find(tab, headline)
        _reveal(row)
        var p = row.mapToItem(null, row.width / 2, row.height / 2)
        _tap(p.x, p.y)
        return dialog()
    }
    // the window on top, as the user sees it
    function dialog() {
        var d = _top()
        if (!d)
            return JSON.stringify({ windows: activeDialogs.length })
        var buttons = []
        for (var i = 0; i < d.buttons.length; i++) {
            var b = d.buttons[i]
            if (!b.visible)
                continue
            buttons.push({ name: b.objectName, text: b.text, variant: b.variant, box: _box(b), focus: b.activeFocus,
                           label: _texts(b.contentItem, []) })
        }
        var flick = d.contentItem
        return JSON.stringify({
            windows: activeDialogs.length, name: d.objectName, title: d.title, text: d.text, icon: d.iconName,
            opened: d.opened, visible: d.visible, modal: d.modal, box: _box(d.background),
            window: [app.contentItem.width, app.contentItem.height],
            headline: _texts(d.header, []), buttons: buttons,
            body: { box: _box(flick), contentHeight: flick.contentHeight, interactive: flick.interactive,
                    texts: _texts(flick.contentItem, []) } })
    }
    function tapButton(name) {
        var d = _top()
        if (!d)  // no window (any more): said as it is, the cell's own expectations tell what that means
            return dialog()
        for (var i = 0; i < d.buttons.length; i++) {
            var b = d.buttons[i]
            if (b.visible && (b.objectName === name || b.text === name)) {
                // a button that is not enabled yet (the share button, for a moment after the window has opened) is
                // waited for, as by a user who reads the text first; then it is tapped, enabled or not
                for (var n = 0; n < 500 && !b.enabled; n++)
                    tc.wait(10)
                var p = b.mapToItem(null, b.width / 2, b.height / 2)
                _tap(p.x, p.y)
                return dialog()
            }
        }
        throw new Error('no button ' + name)
    }
    function tapOutside() {
        var d = _top()
        var box = _box(d.background)
        _tap(box[0] + box[2] / 2, Math.max(2, box[1] / 2))  // on the scrim, above the window
        return dialog()
    }
    // what the root file does for Android's back gesture (main.qml, onClosing): doClose() of the window on top
    function back() {
        _top().doClose()
        tc.wait(450)
        return dialog()
    }
    function key(name) {
        tc.keyClick(name === 'space' ? Qt.Key_Space : name === 'enter' ? Qt.Key_Return : Qt.Key_Escape)
        tc.wait(450)
        return dialog()
    }
    // what QML code could try, to get the log without the window
    function tryToStart() {
        var said = []
        var tries = ['_start_full_log', '_on_full_log_consent_accepted', '_on_full_log_ready', '_collect_full_log',
                     'shareFullLogFile']
        for (var i = 0; i < tries.length; i++) {
            try {
                AppController[tries[i]]()
                said.push(tries[i] + ': called')
            } catch (e) {
                said.push(tries[i] + ': ' + (e instanceof TypeError ? 'TypeError' : '' + e))
            }
        }
        return JSON.stringify(said)
    }
    function emitReady() {
        AppController._fullLogReady()
        tc.wait(100)
        return 'null'
    }
    // a line the QML prints, as the root file prints the link the app was opened with (main.qml, onUriReceived)
    function consoleLog(text) {
        console.log(text)
        return 'null'
    }
}
"""

_DRIVER = r'''
import json, os, sys, time, threading
sys.path.insert(0, sys.argv[3])
m3dir, args = sys.argv[1], json.loads(sys.argv[2])

logs = os.path.join(args['path'], 'logs')
seen = {'open': 0, 'list': 0}


def audit(event, a):
    if event == 'open':
        if isinstance(a[0], (str, bytes, os.PathLike)) and os.fsdecode(a[0]).startswith(logs):
            seen['open'] += 1
    elif event in ('os.listdir', 'os.scandir', 'glob.glob'):
        if a and isinstance(a[0], (str, bytes, os.PathLike)) and os.fsdecode(a[0]).startswith(logs):
            seen['list'] += 1


sys.addaudithook(audit)

from PyQt6 import sip
from PyQt6.QtCore import QObject, QUrl, QEventLoop, pyqtSignal, pyqtSlot, qInstallMessageHandler
from PyQt6.QtGui import QGuiApplication, QFont
from PyQt6.QtQml import QQmlApplicationEngine, qmlRegisterType

from electrum.simple_config import SimpleConfig
from electrum import i18n
from electrum.logging import get_logger
from electrum.gui.qml import qeapp
from electrum.gui.qml.qeconfig import QEConfig

class Dummy(QObject):  # (the module org.electrum exists once a type is registered in it)
    pass


app = QGuiApplication(sys.argv[:1])
app.setFont(QFont('Roboto'))
qmlRegisterType(Dummy, 'org.electrum', 1, 0, 'Dummy')
said = []


class Application:  # what the controller knows of ElectrumQmlApplication: its engine; and its logger, for the handler
    logger = get_logger('electrum.gui.qml.qeapp')


application = Application()


def qt_says(kind, context, text):
    said.append(text)
    # the product's own handler of what Qt and the QML say (console.log too): it writes the line to the log
    qeapp.ElectrumQmlApplication.message_handler(application, kind, context, text)


qInstallMessageHandler(qt_says)

sc = SimpleConfig({'electrum_path': args['path']})
if 'scale' in args:
    sc.set_key('qml_m3_text_scale', args['scale'], save=True)
if 'language' in args:  # the fork's catalogue, compiled by the cell into a directory of its own
    from electrum.gui.common_qt.i18n import ElectrumTranslator
    i18n.FORK_LOCALE_DIR = args['locale']
    i18n.set_language(args['language'])
    translator = ElectrumTranslator()
    app.installTranslator(translator)
config = QEConfig(sc)


class Daemon(QObject):  # QEDaemon.instance: only what the controller's __init__ connects to
    walletLoaded = pyqtSignal()
    currentWallet = None
    daemon = None  # no wallet is open


qeapp.QEDaemon.instance = Daemon()

saved, shared, plain, toasts = [], [], [], []
hold = threading.Event()
hold.set()


failing = []  # the next saves fail (no room in Downloads, say) while this is not empty


def save(filename, chunks):
    if failing:
        raise Exception('no room')
    saved.append({'filename': filename, 'text': b''.join(chunks).decode('utf-8')})
    return 'content://downloads/' + filename


anonymised = []  # what "Share log file" saves, through its own helper


def save_text(filename, text):
    anonymised.append({'filename': filename, 'text': text})
    return 'content://downloads/' + filename


qeapp._save_chunks_to_downloads = save
qeapp._save_text_to_downloads = save_text
qeapp._share_file = lambda uri, title: shared.append({'uri': uri, 'title': title})
qeapp.systemSdkVersion = args.get('sdk', 35)
collect = qeapp._collect_full_log


def slow_collect(*a, **kw):  # the product's collection, started when the cell lets it
    hold.wait(30)
    return collect(*a, **kw)


qeapp._collect_full_log = slow_collect
read_recent = qeapp.read_recent_logs
reading = []  # how the end of the log is read next: 'error' (the reading fails), 'empty' (there is no log); else as it is


def read_recent_logs(*a, **kw):
    if reading == ['error']:
        raise RuntimeError('canary boom')
    if reading == ['empty']:
        return ''
    return read_recent(*a, **kw)


qeapp.read_recent_logs = read_recent_logs


class Controller(qeapp.QEAppController):
    @pyqtSlot(result=bool)
    def isAndroid(self):
        return args.get('android', True)

    def bindIntent(self):
        pass

    @pyqtSlot(str, str)
    def doShare(self, data, title):
        plain.append({'text': data, 'title': title})

    # BR-596: every M3 button calls haptic() on a tap; the product's calls Android's view, which this scene has not
    @pyqtSlot()
    def haptic(self):
        pass


application.engine = QQmlApplicationEngine()
controller = Controller(application, {})
controller.userNotify.connect(lambda _wallet, message: toasts.append(message))
ctx = application.engine.rootContext()
ctx.setContextProperty('Config', config)
ctx.setContextProperty('AppController', controller)
ctx.setContextProperty('SCENE_WIDTH', args.get('width', 360))
ctx.setContextProperty('SCENE_HEIGHT', args.get('height', 800))
application.engine.load(os.path.join(m3dir, 'main.qml'))  # as ElectrumGui._load_main_qml: a path, the root file
if not application.engine.rootObjects():
    print('JSON ' + json.dumps({'error': said[-5:]}), flush=True)
    os._exit(0)
w = application.engine.rootObjects()[0]


def settle(seconds=0.3):
    t0 = time.monotonic()
    while time.monotonic() - t0 < seconds:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
        time.sleep(0.005)


def windows():
    return [c for c in controller.findChildren(QObject, 'fullLogConsent') if not sip.isdeleted(c)]


former = []  # consent windows the cell kept a hand on
at_closed = []  # for each of them: the emissions of `accepted` made as it closed


def step(op, arg):
    if op == 'q':           # a function of the scene: its answer is JSON
        answer = json.loads(getattr(w, arg[0])(*arg[1:]))
        settle(0.1)
        return answer
    if op == 'settle':
        return settle(arg)
    if op == 'switch':      # the switch "Write a log file", as its row writes it
        config.writeLogsToDisk = arg
        return settle()
    if op == 'zero':
        seen.update(open=0, list=0)
        del saved[:], shared[:], plain[:], toasts[:]
        return None
    if op == 'counts':
        return {'open': seen['open'], 'list': seen['list'], 'saved': len(saved), 'shared': len(shared),
                'plain': len(plain), 'toasts': list(toasts), 'windows': len(windows()),
                'consent': controller._full_log_consent is not None, 'busy': controller._full_log_busy}
    if op == 'wait':        # until the run and its window are over ('run': the run alone)
        t0 = time.monotonic()
        while (controller._full_log_busy or (arg != 'run' and controller._full_log_consent is not None)) \
                and time.monotonic() - t0 < 30:
            settle(0.05)
        settle(0.2)
        return time.monotonic() - t0 < 30
    if op == 'saved':
        return list(saved)
    if op == 'anonymised':  # after "Share log file": waits for its thread
        t0 = time.monotonic()
        while controller._log_file_busy and time.monotonic() - t0 < 30:
            settle(0.05)
        settle(0.2)
        return list(anonymised)
    if op == 'shared':
        return list(shared)
    if op == 'plain':
        return list(plain)
    if op == 'sdk':
        qeapp.systemSdkVersion = arg
        return None
    if op == 'fail_save':   # saving to Downloads fails (True) or works again (False)
        failing.append(1) if arg else failing.clear()
        return None
    if op == 'reading':     # the end of the log cannot be read ('error'), is not there ('empty'), or is as it is (None)
        reading[:] = [arg] if arg else []
        return None
    if op == 'hold':        # the collection waits (True) or goes on (False)
        hold.clear() if arg else hold.set()
        return settle(0.2)
    if op == 'keep':        # a hand on the consent window that is open now
        former.append(controller._full_log_consent)
        return len(former)
    if op == 'emit':        # `accepted` of the window on screen, bare, this many times
        for _ in range(arg):
            controller._full_log_consent.accepted.emit()
        return settle(0.2)
    if op == 'emit_former':  # `accepted` of a window that has closed, if it still exists
        alive = [d for d in former if not sip.isdeleted(d)]
        for d in alive:
            d.accepted.emit()
        settle(0.2)
        return len(alive)
    if op == 'emit_at_closed':  # ... and at the moment it closes, before it is deleted
        d = controller._full_log_consent
        fired = []
        d.closed.connect(lambda: (fired.append(1), d.accepted.emit()))
        at_closed.append(fired)
        return None
    if op == 'fired':
        return [len(x) for x in at_closed]
    if op == 'destroy':     # the window dies without `closed`
        d = controller._full_log_consent
        sip.delete(d)
        return settle(0.2)
    if op == 'break':       # the file of the window cannot be found
        controller.FULL_LOG_CONSENT_QML = arg
        return None
    if op == 'ask':         # the slot itself, as QML calls it
        controller.askToShareFullLogFile()
        return settle(0.3)
    if op == 'invokable':   # what a QML caller can reach on the controller, by a part of the name
        mo = controller.metaObject()
        names = {bytes(mo.method(i).name()).decode() for i in range(mo.methodCount())}
        return sorted(n for n in names if arg.lower() in n.lower())
    if op == 'config':      # the user's config file, as it is on the disk
        path = os.path.join(args['path'], 'config')
        if not os.path.exists(path):
            return {}
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    if op == 'said':        # what Qt and the QML said, without the lines a filter names
        return [x for x in said if not any(skip in x for skip in arg)]
    raise SystemExit('unknown step ' + op)


settle(0.4)
out = {'results': [step(op, arg) for op, arg in args['steps']]}
print('JSON ' + json.dumps(out), flush=True)
os._exit(0)
'''


def _write_logs(path, older=GOLDEN_OLDER_LOG, newer=GOLDEN_NEWER_LOG):
    logs = os.path.join(path, 'logs')
    os.makedirs(logs)
    for n, (name, text) in enumerate((('electrum_log_20261115T000000Z_1.log', older),
                                      ('electrum_log_20261116T000000Z_2.log', newer))):
        with open(os.path.join(logs, name), 'w', encoding='utf-8') as f:
            f.write(text)
        os.utime(os.path.join(logs, name), (1_000_000 + n, 1_000_000 + n))


class _Scenes(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix='full-log-scene-')
        cls.addClassCleanup(shutil.rmtree, cls.tmp)
        cls.m3 = os.path.join(cls.tmp, 'electrum', 'gui', 'qml', 'components_m3')
        shutil.copytree(M3, cls.m3)
        shutil.copytree(ICONS, os.path.join(cls.tmp, 'electrum', 'gui', 'icons', 'm3'))
        shutil.copytree(os.path.join(ROOT, 'electrum', 'gui', 'fonts'), os.path.join(cls.tmp, 'electrum', 'gui', 'fonts'))
        with open(os.path.join(cls.m3, 'main.qml'), 'w', encoding='utf-8') as f:
            f.write(_SCENE)

    def locale(self) -> str:
        """the fork's catalogue as the APK build compiles it (the tool's own `compile`, into a directory of the cell)"""
        locale = os.path.join(self.tmp, 'locale')
        if not os.path.isdir(locale):
            subprocess.run([sys.executable, '-I', os.path.join(ROOT, 'contrib', 'platurum', 'locale', 'i18n_tool.py'),
                            '--root', ROOT, 'compile', '--out', locale], check=True, capture_output=True)
        return locale

    def play(self, steps, logs=True, **args):
        """Runs the scene and the steps in a new process, over a new data directory with the fixture logs; returns
        the answers of the steps."""
        path = tempfile.mkdtemp(prefix='full-log-data-')
        self.addCleanup(shutil.rmtree, path)
        if logs:
            _write_logs(path)
        self.path = path
        args = dict(args, steps=steps, path=path)
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
        proc = subprocess.run([sys.executable, '-c', _DRIVER, self.m3, json.dumps(args), ROOT],
                              capture_output=True, text=True, env=env, timeout=240)
        lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
        if not lines:
            raise AssertionError(f'scene failed (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-4000:]}')
        out = json.loads(lines[-1][5:])
        if 'error' in out:
            raise AssertionError('scene did not load: %r' % out['error'])
        return out['results']


ROWS = ['q', ['rows', json.dumps([SWITCH, ROW_ABOVE, ROW])]]
NOTHING = {'open': 0, 'list': 0, 'saved': 0, 'shared': 0, 'plain': 0, 'toasts': [], 'windows': 0, 'consent': False,
           'busy': False}
ON = [['switch', True], ['zero', None]]  # the log file switch on; then the counters start (the switch opens a file)
TAP = ['q', ['tapRow', ROW]]
COUNTS = ['counts', None]
CANCEL, SHARE = 'fullLogConsentCancel', 'fullLogConsentShare'


class TestTheRow(_Scenes):
    """Acceptance 1: a row of its own right under «Share log file», on Android, while the log file switch is on."""

    def test_the_row_is_shown_with_the_switch_and_goes_with_it(self):
        off, _, on, _, off_again = self.play([ROWS, ['switch', True], ROWS, ['switch', False], ROWS])
        self.assertEqual([(r['headline'], r['visible']) for r in off], [(SWITCH, True), (ROW_ABOVE, False), (ROW, False)])
        self.assertEqual([(r['headline'], r['visible']) for r in on], [(SWITCH, True), (ROW_ABOVE, True), (ROW, True)])
        self.assertEqual([r['visible'] for r in off_again], [True, False, False])
        switch, above, row = on
        self.assertLess(switch['y'], above['y'])
        self.assertEqual(above['y'] + above['height'], row['y'])  # right under it
        self.assertEqual((row['height'], row['icon'], row['leftPadding']),
                         (above['height'], 'share', above['leftPadding']))
        self.assertGreaterEqual(row['height'], 48)

    def test_off_android_there_is_no_row_and_the_slot_opens_nothing(self):
        _, rows, _, _, counts = self.play([['switch', True], ROWS, ['zero', None], ['ask', None], COUNTS],
                                          android=False)
        self.assertEqual([r['visible'] for r in rows], [False, False, False])  # (the switch is an Android row too)
        self.assertEqual(counts, NOTHING)

    def test_the_row_above_still_asks_its_own_question_and_shares_the_anonymised_file(self):
        opened, after_no, none_yet, _, after_yes, files, counts, stored = self.play(ON + [
            ['q', ['tapRow', ROW_ABOVE]], ['q', ['tapButton', 'No']], ['anonymised', None],
            ['q', ['tapRow', ROW_ABOVE]], ['q', ['tapButton', 'Yes']], ['anonymised', None], COUNTS,
            ['config', None]])[2:]
        self.assertEqual(64, len(stored['logs_sharing_key']))  # its key of the labels, as before
        self.assertEqual((opened['name'], opened['title'], [b['text'] for b in opened['buttons']]),
                         ('', 'Share log file', ['Yes', 'No']))
        self.assertTrue(opened['text'].startswith('The file will contain the part of the log about Lightning payments'))
        self.assertTrue(opened['text'].endswith('Send it only to the developers.'))
        self.assertEqual((after_no['windows'], none_yet, after_yes['windows']), (0, [], 0))
        self.assertEqual(1, len(files))
        self.assertRegex(files[0]['filename'], r'^platurum-log-\d{8}-\d{6}\.txt$')
        self.assertIn('error reported by <node ', files[0]['text'])
        self.assertNotIn(GOLDEN_NODE_A[:10], files[0]['text'])
        # the full log had no part in it: none of its files, none of its windows
        self.assertEqual((counts['saved'], counts['plain'], counts['windows'], counts['shared']), (0, 0, 0, 1))


# the name of the row in languages where it is long, as their catalogues have it (letters of the app's own font)
ROW_ES = 'Compartir archivo de registro completo'
ROW_EL = 'Κοινοποίηση πλήρους αρχείου καταγραφής'


class TestTheNameOfTheRow(_Scenes):
    """BR-95, fix round 1 (A-F2): on a phone 360 wide the name of the row is whole, on as many lines as it needs -
    by the row's own text item (the text it shows, whether Qt cut it, its lines), not by pixels."""

    def test_the_name_is_whole_at_the_normal_and_at_the_largest_text_size(self):
        # the lines each name takes at 100 % and at 150 %, as measured with no limit of lines: the control that
        # these are the names one line, and at the largest size two lines, are too short for (and that English fits)
        names = {None: (ROW, 1, 1), 'ru_RU': (ROW_RU, 2, 2), 'es_ES': (ROW_ES, 2, 3), 'el_GR': (ROW_EL, 2, 3)}
        for language, (name, *lines) in names.items():
            for scale, expected_lines in zip((100, 150), lines):
                with self.subTest(language=language, scale=scale):
                    args = dict(language=language, locale=self.locale()) if language else {}
                    shown = self.play([['switch', True], ['q', ['rowHeadline', name]]], width=360, scale=scale,
                                      **args)[1]
                    self.assertEqual(shown['found'], True)  # the row has this name in this language
                    # the text item shows the name itself (a name that does not fit its lines is shown shortened,
                    # with "…" put in the text: Qt then does not call it cut), and Qt has cut nothing of it
                    self.assertEqual([(t['text'], t['truncated'], t['lines']) for t in shown['texts']],
                                     [(name, False, expected_lines)])


class TestTheConsent(_Scenes):
    """Acceptance 2: the window before anything is read or written; «Cancel», the back gesture and a tap outside
    leave no file and no read log; the consent is not remembered."""

    def test_the_window_says_what_the_file_holds_and_cancel_is_the_button_at_hand(self):
        d, counts = self.play(ON + [TAP, COUNTS])[2:]
        self.assertEqual((d['windows'], d['name'], d['title'], d['text'], d['icon'], d['modal']),
                         (1, 'fullLogConsent', ROW, CONSENT_TEXT, 'warning', True))
        self.assertEqual([(b['name'], b['text'], b['variant']) for b in d['buttons']],
                         [(CANCEL, 'Cancel', 'filled'), (SHARE, ROW, 'text')])
        self.assertEqual([b['focus'] for b in d['buttons']], [True, False])
        # nothing was read, written or shared to show it
        self.assertEqual(counts, dict(NOTHING, windows=1, consent=True))

    def test_every_way_out_but_the_share_button_leaves_no_file_and_no_read_log(self):
        ways = {'cancel': ['tapButton', CANCEL], 'outside': ['tapOutside'], 'back': ['back'],
                'the key at hand': ['key', 'space'], 'escape': ['key', 'escape']}
        steps = ON + [['config', None]]
        for way in ways.values():
            steps += [TAP, ['q', way], ['wait', None], COUNTS]
        # ... and then, in the same process, the one way that does read: the counter of the zeros above is alive
        steps += [['config', None], TAP, ['q', ['tapButton', SHARE]], ['wait', None], COUNTS]
        stored_before, *results, _, _, _, accepted = self.play(steps)[2:]
        for n, name in enumerate(ways):
            opened, closed, waited, counts = results[4 * n:4 * n + 4]
            with self.subTest(way=name):
                self.assertEqual((opened['windows'], opened['name']), (1, 'fullLogConsent'))  # it was asked again
                self.assertEqual(closed['windows'], 0)
                self.assertTrue(waited)
                self.assertEqual(counts, NOTHING)
        self.assertEqual(results[-1], stored_before)  # nothing was stored
        self.assertEqual(stored_before['log_to_file'], True)
        # three log files (the two of the fixture and this process's own), each opened once for each of the two parts
        self.assertEqual((accepted['saved'], accepted['open']), (1, 6))
        self.assertGreaterEqual(accepted['list'], 2)  # (each part lists the directory at least once)

    def test_qml_can_only_ask(self):
        tries, names, counts = self.play(ON + [['q', ['tryToStart']], ['invokable', 'log'], COUNTS])[2:]
        self.assertEqual(tries, ['_start_full_log: TypeError', '_on_full_log_consent_accepted: TypeError',
                                 '_on_full_log_ready: TypeError', '_collect_full_log: TypeError',
                                 'shareFullLogFile: TypeError'])
        self.assertEqual(names, ['_fullLogReady', '_logFileReady', 'askToShareFullLogFile', 'shareLogFile'])
        self.assertEqual(counts, NOTHING)

    def test_the_signal_of_the_run_emitted_by_qml_shares_nothing(self):
        counts = self.play(ON + [['q', ['emitReady']], COUNTS])[-1]
        self.assertEqual(counts, NOTHING)


def _file_of(saved):
    """the lines of the fixture logs in the saved file: the live log of the scene's own process comes after them in
    part 2 (the switch is on, so the process writes a log file of its own, the newest)"""
    header, rest = saved['text'].split('=====\n', 1)
    part_1, part_2 = rest.split(SEPARATOR)
    return header + '=====\n', part_1, part_2


class TestAnAcceptedRun(_Scenes):
    """Acceptance 2 and 3: after «Share full log file» of the window, and only then: the log is read, one file is
    made, the system sheet is opened."""

    def test_one_consent_one_file_and_the_next_tap_asks_again(self):
        stored_before, before, _, waited, counts, saved, shared, again, _, stored = self.play(ON + [
            ['config', None], TAP, ['q', ['tapButton', SHARE]], ['wait', None], COUNTS, ['saved', None],
            ['shared', None], TAP, ['q', ['tapButton', CANCEL]], ['config', None]])[2:]
        self.assertEqual(before['name'], 'fullLogConsent')
        self.assertTrue(waited)
        self.assertEqual((counts['saved'], counts['shared'], counts['plain'], counts['windows'], counts['busy']),
                         (1, 1, 0, 0, False))
        self.assertGreater(counts['open'], 0)  # the counter of «nothing read» is alive
        self.assertGreater(counts['list'], 0)
        self.assertRegex(saved[0]['filename'], r'^platurum-full-log-\d{8}-\d{6}\.txt$')
        self.assertEqual(counts['toasts'], ['Collecting the log...', 'Saved to Downloads: ' + saved[0]['filename']])
        self.assertEqual(shared, [{'uri': 'content://downloads/' + saved[0]['filename'], 'title': ROW}])
        header, part_1, part_2 = _file_of(saved[0])
        self.assertEqual(header, HEADER)
        self.assertEqual(part_1, GOLDEN_PART_1)
        self.assertTrue(part_2.startswith(GOLDEN_OLDER_LOG + GOLDEN_NEWER_LOG))
        self.assertIn(f'error reported by {GOLDEN_NODE_A}.', part_2)
        # the consent is not remembered: the window again, and nothing new is stored
        self.assertEqual((again['windows'], again['name']), (1, 'fullLogConsent'))
        self.assertEqual(stored, stored_before)
        self.assertNotIn('logs_sharing_key', stored)  # (the key the row above stores: see TestTheRow)

    def test_what_the_qml_prints_is_in_the_file_and_a_withdrawal_link_in_it_is_cut_out(self):
        link = 'lnurl1dp68gurn8ghj7um9wfmxjcm99e3k7mf0v9cxj0m385ekvcenxc6r2c35xvukxefcv5mkvv34x5ekzd3ev56nyd3hxqurzepex'
        saved = self.play(ON + [
            ['q', ['consoleLog', 'uri received (main): lightning:' + link]], ['q', ['consoleLog', 'the control line']],
            TAP, ['q', ['tapButton', SHARE]], ['wait', None], ['saved', None]])[-1]
        part_2 = _file_of(saved[0])[2]
        self.assertRegex(part_2, r'\| +WARNING \| gui\.qml\.qeapp \| the control line\n')
        self.assertRegex(part_2, r'\| +WARNING \| gui\.qml\.qeapp \| uri received \(main\): <lnurl removed>\n')
        self.assertNotIn(link[:40], saved[0]['text'])

    def test_a_file_that_cannot_be_saved_is_not_shared_and_the_row_works_again(self):
        _, _, _, waited, failed, shared, _, _, _, _, again = self.play(ON + [
            ['fail_save', True], TAP, ['q', ['tapButton', SHARE]], ['wait', None], COUNTS, ['shared', None],
            ['fail_save', False], TAP, ['q', ['tapButton', SHARE]], ['wait', None], COUNTS])[2:]
        self.assertTrue(waited)
        self.assertEqual(failed['toasts'], ['Collecting the log...', "Could not save the log: Exception('no room')"])
        self.assertEqual((failed['saved'], failed['shared'], failed['plain'], failed['busy']), (0, 0, 0, False))
        self.assertEqual(shared, [])  # no system sheet for a file that does not exist
        self.assertEqual((again['saved'], again['shared'], again['busy']), (1, 1, False))

    def test_a_window_left_open_after_its_file_was_made_cannot_make_another(self):
        # (a bare emission of `accepted` does not close the window: the run ends, the window is still there)
        _, _, _, first, _, _, second, _, closed = self.play(ON + [
            TAP, ['emit', 1], ['wait', 'run'], COUNTS, ['emit', 1], ['wait', 'run'], COUNTS,
            ['q', ['tapButton', CANCEL]], ['wait', None]])[2:]
        self.assertEqual((first['saved'], first['consent'], first['busy']), (1, True, False))
        self.assertEqual((second['saved'], second['shared'], second['consent']), (1, 1, True))
        self.assertTrue(closed)

    def test_two_accepts_of_one_window_make_one_file(self):
        # (a bare emission of the signal, twice: it starts what `accepted` starts and does not close the window)
        _, _, waited, counts, _, closed = self.play(ON + [
            TAP, ['emit', 2], ['wait', 'run'], COUNTS, ['q', ['tapButton', CANCEL]], ['wait', None]])[2:]
        self.assertTrue(waited)
        self.assertEqual((counts['saved'], counts['shared'], counts['toasts'][0], len(counts['toasts'])),
                         (1, 1, 'Collecting the log...', 2))
        self.assertTrue(closed)

    def test_while_a_file_is_collected_nothing_starts_another_and_the_signal_from_qml_takes_nothing(self):
        steps = ON + [['hold', True], TAP, ['q', ['tapButton', SHARE]], COUNTS,  # the collection waits
                      ['q', ['emitReady']], COUNTS,                               # QML emits the signal of the run
                      ['ask', None], TAP, COUNTS,                                 # a tap while busy
                      ['hold', False], ['wait', None], COUNTS, ['saved', None]]
        r = self.play(steps)[2:]
        busy, after_emit, after_tap, done, saved = r[3], r[5], r[8], r[11], r[12]
        self.assertEqual((busy['busy'], busy['saved'], busy['toasts']), (True, 0, ['Collecting the log...']))
        self.assertEqual((after_emit['busy'], after_emit['saved'], after_emit['shared']), (True, 0, 0))
        self.assertEqual((after_tap['windows'], after_tap['consent'], after_tap['saved']), (0, False, 0))
        self.assertEqual((done['busy'], done['saved'], done['shared']), (False, 1, 1))
        header, part_1, part_2 = _file_of(saved[0])
        self.assertEqual((header, part_1), (HEADER, GOLDEN_PART_1))  # the whole content, once
        self.assertTrue(part_2.startswith(GOLDEN_OLDER_LOG + GOLDEN_NEWER_LOG))


class TestACollectionThatFails(_Scenes):
    """BR-95, fix round 1 (B-F6): a collection that fails, or finds no log, says so, shares nothing and leaves the row
    working. The state is made where the end of the log is read (`read_recent_logs` answers with an error, or with
    no text); the product's collection, its thread and its handler of the result are the real ones."""

    def _run(self, how):
        r = self.play(ON + [['reading', how], TAP, ['q', ['tapButton', SHARE]], ['wait', None], COUNTS,
                            ['reading', None], ['zero', None], TAP, ['q', ['tapButton', SHARE]], ['wait', None],
                            COUNTS])[2:]
        return r[3], r[4], r[9], r[10]

    def test_a_collection_that_raises_says_so_and_the_row_works_again(self):
        waited, failed, waited_again, again = self._run('error')
        self.assertEqual(failed['toasts'],
                         ['Collecting the log...', "Could not collect the log: RuntimeError('canary boom')"])
        self.assertEqual((failed['busy'], failed['saved'], failed['shared'], failed['plain'], failed['windows']),
                         (False, 0, 0, 0, 0))
        self.assertEqual((again['saved'], again['shared'], again['busy']), (1, 1, False))
        self.assertEqual((waited, waited_again), (True, True))  # (neither run was waited for in vain)

    def test_without_a_log_it_says_that_the_log_is_empty_and_the_row_works_again(self):
        waited, failed, waited_again, again = self._run('empty')
        self.assertEqual(failed['toasts'], ['Collecting the log...', 'The log is empty'])
        self.assertEqual((failed['busy'], failed['saved'], failed['shared'], failed['plain'], failed['windows']),
                         (False, 0, 0, 0, 0))
        self.assertEqual((again['saved'], again['shared'], again['busy']), (1, 1, False))
        self.assertEqual((waited, waited_again), (True, True))  # (neither run was waited for in vain)


class TestTheShareButtonIsArmedLate(_Scenes):
    """BR-95, fix round 1 (A-F1): the share button of the window takes a tap only when the window has been fully
    open for a second; until then it is disabled and looks so. The row can lie where that button comes up, and the
    second tap of a double tap on the row must not be a consent. «Cancel» works at once.
    The second tap of these cells comes at its own time after the first (the scene's tapRowThen): the wait that the
    other cells make after a tap, long enough for the window to open, is not made between the two."""

    # where the buttons are: read from a window that is fully open, which is then cancelled
    PLACES = [TAP, ['q', ['placesOfButtons']], ['q', ['tapButton', CANCEL]], ['wait', None], ['zero', None]]

    @staticmethod
    def _at(place, d, name) -> bool:
        """whether `place` is the centre of the button `name` of the open window `d`"""
        box = next(b['box'] for b in d['buttons'] if b['name'] == name)
        return abs(place[0] - (box[0] + box[2] / 2)) < 0.5 and abs(place[1] - (box[1] + box[3] / 2)) < 0.5

    def test_a_tap_at_the_place_of_the_share_button_while_the_window_opens_is_no_consent(self):
        for gap in (60, 120, 200, 300, 'opened'):
            with self.subTest(gap=gap):
                r = self.play(ON + self.PLACES + [
                    ['q', ['tapRowThen', ROW, gap, SHARE, False]], ['wait', 'run'], COUNTS, ['q', ['dialog']],
                    ['q', ['tapButton', SHARE]], ['wait', None], COUNTS])[2:]
                second, counts, d, later = r[5], r[7], r[8], r[11]
                print(f"second tap {second['after']} ms after the row's (asked: {gap}): window opened: "
                      f"{second['opened']}, share button enabled: {second['button'] and second['button']['enabled']}")
                if gap == 'opened':
                    self.assertEqual(second['opened'], True)
                else:
                    self.assertGreaterEqual(second['after'], gap)
                # the button was there, and not enabled
                self.assertEqual(second['button'] and second['button']['enabled'], False)
                # nothing was read, saved or shared, and the window is still there to be read
                self.assertEqual(counts, dict(NOTHING, windows=1, consent=True))
                self.assertEqual((d['windows'], d['name']), (1, 'fullLogConsent'))
                # the control, in the same process: the place of the second tap is the share button's, and a tap
                # there once the button is enabled makes the file
                self.assertTrue(self._at(second['place'], d, SHARE), (second['place'], d['buttons']))
                self.assertEqual((later['saved'], later['shared'], later['windows']), (1, 1, 0))

    def test_a_finger_that_was_down_before_the_button_was_armed_does_not_consent_when_it_is_lifted(self):
        r = self.play(ON + self.PLACES + [
            ['q', ['tapRowThen', ROW, 300, SHARE, True]], ['wait', 'run'], COUNTS, ['q', ['dialog']]])[2:]
        second, counts, d = r[5], r[7], r[8]
        self.assertEqual((second['button'] and second['button']['enabled'], second['enabledAtRelease']),
                         (False, True))  # down on a button that was not enabled, lifted from an enabled one
        self.assertEqual(counts, dict(NOTHING, windows=1, consent=True))
        self.assertTrue(self._at(second['place'], d, SHARE), (second['place'], d['buttons']))

    def test_cancel_works_at_once_while_the_window_opens(self):
        r = self.play(ON + self.PLACES + [
            ['q', ['tapRowThen', ROW, 120, CANCEL, False]], ['wait', None], COUNTS])[2:]
        second, counts = r[5], r[7]
        self.assertEqual(second['button'] and second['button']['enabled'], True)
        self.assertEqual(counts, NOTHING)  # the window is gone, nothing was read

    def test_the_button_is_armed_a_second_after_the_window_has_opened_and_looks_disabled_until_then(self):
        a, d, _, _, counts = self.play(ON + [
            ['q', ['armingOfShare', ROW]], ['q', ['dialog']], ['q', ['tapButton', SHARE]], ['wait', None],
            COUNTS])[2:]
        print(f"the window opened {a['opened']} ms after the row's tap; its share button was enabled at {a['armed']} ms"
              f" ({a['armed'] - a['opened']} ms later)")
        self.assertEqual(a['delay'], 1000)  # the number of the window, in ms
        # not before a second has passed since the finger left the row
        self.assertGreaterEqual(a['armed'], 1000)
        # ... and the second is counted from the moment the window was fully open, not from the tap (the two
        # moments are read between events of one thread; 100 ms are left for what that reading can be late by)
        self.assertGreaterEqual(a['armed'] - a['opened'], 900)
        # how it looks: the label in the colour of a disabled button (the text colour at 38 %), then in the
        # colour of a text button; the two colours are told apart
        self.assertEqual((a['before']['enabled'], a['before']['color']), (False, a['disabled']))
        self.assertEqual((a['after']['enabled'], a['after']['color']), (True, a['primary']))
        self.assertTrue(a['disabled'].startswith('#61') and len(a['disabled']) == 9, a['disabled'])
        self.assertNotEqual(a['disabled'][3:], a['primary'][1:])
        # ... and a deliberate tap on the armed button is the consent
        self.assertEqual([b['name'] for b in d['buttons']], [CANCEL, SHARE])
        self.assertEqual((counts['saved'], counts['shared']), (1, 1))


class TestAClosingWindowTakesNoConsent(_Scenes):
    """BR-95, fix round 2 (R1): a window that is being closed takes no consent. A tap outside the window and Escape
    close it by Qt's own way, not by «Cancel»; while its closing transition runs, the window is still on the screen
    and still gets the taps. A tap where the share button is must then be no consent, and the button must look
    disabled from the moment the closing starts.
    The second tap of these cells comes at its own time after the dismissal (the scene's dismissThenTapShare: no
    other wait is made between the two). Every sequence is followed, in the same process, by its control: the same
    sequence without the dismissal, which makes the file.
    How long the closing lasts is the style's and is not asserted: the cells print whether the window was still
    shown at the tap. Measured offscreen; a device can differ."""

    # ms between the dismissal and the tap; at the first three the window must still be closing (it is asserted),
    # at the last two it is closing or already gone, as the machine has it (it is printed)
    GAPS = (0, 40, 120, 150, 180)
    SURELY_CLOSING = (0, 40, 120)

    @staticmethod
    def _sequence(when, how, gap):
        return [['q', ['dismissThenTapShare', ROW, when, how, gap]], ['wait', None], COUNTS, ['zero', None]]

    def _no_consent(self, tap, waited, counts, closing):
        print(f"dismissed {tap['dismissedAt']} ms after the window opened, tapped {tap['gap']} ms later: window shown: "
              f"{tap['shown']}, open: {tap['opened']}, share button: {tap['button']} -> opens of the log: "
              f"{counts['open']}, saved: {counts['saved']}, shared: {counts['shared']}")
        if closing:  # the tap came while the window was closing: shown, and not open any more
            self.assertEqual((tap['shown'], tap['opened']), (True, False))
        self.assertTrue(waited)
        self.assertEqual(counts, NOTHING)  # nothing was read, saved or shared, and no window is left
        if tap['button'] is not None:  # the window is still on the screen: its share button is disabled and looks so
            self.assertEqual((tap['button']['enabled'], tap['button']['color']), (False, tap['disabled']))
            self.assertNotEqual(tap['disabled'][3:], tap['primary'][1:])  # (the two colours are told apart)

    def _consent(self, tap, waited, counts):
        """the control: the same taps at the same times without the dismissal are a consent"""
        self.assertEqual((tap['button']['enabled'], tap['button']['color'], tap['shown'], tap['opened']),
                         (True, tap['primary'], True, True))
        self.assertTrue(waited)
        # three log files (the two of the fixture and this process's own), each opened once for each of the two parts
        self.assertEqual((counts['saved'], counts['shared'], counts['open'], counts['windows']), (1, 1, 6, 0))

    def _an_armed_window_dismissed_by(self, how):
        steps = list(ON)
        for gap in self.GAPS:
            steps += self._sequence('armed', how, gap) + self._sequence('armed', 'none', gap)
        r = self.play(steps)[2:]
        for n, gap in enumerate(self.GAPS):
            tap, waited, counts, _, control, control_waited, control_counts = r[8 * n:8 * n + 7]
            with self.subTest(gap=gap):
                # the button was armed, and looked so, when the window was dismissed
                self.assertEqual((tap['before']['enabled'], tap['before']['color']), (True, tap['primary']))
                self.assertGreaterEqual(tap['gap'], gap)
                self._consent(control, control_waited, control_counts)
                self._no_consent(tap, waited, counts, closing=gap in self.SURELY_CLOSING)

    def test_a_tap_at_the_share_button_of_a_window_closed_by_a_tap_outside_is_no_consent(self):
        self._an_armed_window_dismissed_by('outside')

    def test_a_tap_at_the_share_button_of_a_window_closed_by_escape_is_no_consent(self):
        self._an_armed_window_dismissed_by('escape')

    def test_a_window_dismissed_just_before_the_button_is_armed_is_not_armed_while_it_closes(self):
        # dismissed 900 ms after it opened, a tenth of a second before its button is armed, and tapped 150 ms later:
        # the second that arms the button ends while the window closes
        for how in ('outside', 'escape'):
            with self.subTest(how=how):
                tap, waited, counts, _, control, control_waited, control_counts = self.play(
                    ON + self._sequence(900, how, 150) + self._sequence(900, 'none', 150))[2:9]
                # the button was not armed when the window was dismissed, and the tap came after the second
                self.assertEqual((tap['before']['enabled'], tap['before']['color']), (False, tap['disabled']))
                self.assertGreaterEqual(tap['tappedAt'], 1000)
                # the control: left open, the window has armed its button by the time of that tap
                self.assertEqual(control['before']['enabled'], False)
                self._consent(control, control_waited, control_counts)
                self._no_consent(tap, waited, counts, closing=True)


class TestTheWindowsLife(_Scenes):
    """One window at a time, owned by the controller; a window that has closed can start nothing and is gone."""

    def test_a_window_that_was_cancelled_cannot_start_a_run_any_more(self):
        _, _, _, _, waited, fired, emitted, counts = self.play(ON + [
            TAP, ['keep', None], ['emit_at_closed', None], ['q', ['tapButton', CANCEL]], ['wait', None],
            ['fired', None], ['emit_former', None], COUNTS])[2:]
        self.assertTrue(waited)
        self.assertEqual(fired, [1])  # `accepted` was emitted as the window closed, before it was deleted
        self.assertEqual(emitted, 0)  # ... and afterwards the window does not exist
        self.assertEqual(counts, NOTHING)

    def test_after_a_finished_run_a_second_accept_of_its_window_starts_nothing(self):
        r = self.play(ON + [TAP, ['keep', None], ['emit_at_closed', None], ['q', ['tapButton', SHARE]],
                            ['wait', None], ['fired', None], ['emit_former', None], ['wait', None], COUNTS])[2:]
        fired, emitted, counts = r[5], r[6], r[8]
        self.assertEqual((fired, emitted), ([1], 0))
        self.assertEqual((counts['saved'], counts['shared'], counts['windows'], counts['busy']), (1, 1, 0, False))

    def test_a_second_tap_while_the_window_is_open_opens_no_second_one(self):
        first, _, second, counts = self.play(ON + [TAP, ['ask', None], ['q', ['dialog']], COUNTS])[2:]
        self.assertEqual((first['windows'], second['windows'], counts['windows']), (1, 1, 1))

    def test_no_window_is_left_after_many_taps(self):
        steps = list(ON)
        for way in (['tapButton', CANCEL], ['back'], ['tapOutside'], ['tapButton', CANCEL], ['key', 'escape']):
            steps += [TAP, ['q', way]]
        counts = self.play(steps + [['wait', None], COUNTS])[-1]
        self.assertEqual(counts, NOTHING)

    def test_a_window_that_cannot_be_made_collects_nothing_and_says_so(self):
        _, opened, counts, _, _, again = self.play(ON + [
            ['break', 'NoSuchWindow.qml'], TAP, COUNTS, ['break', 'FullLogConsentDialog.qml'], ['zero', None], TAP])[2:]
        self.assertEqual(opened, {'windows': 0})
        self.assertEqual(counts, dict(NOTHING, toasts=['Could not collect the log']))
        self.assertEqual((again['windows'], again['name']), (1, 'fullLogConsent'))  # the control: the file, found

    def test_a_window_that_died_without_closing_does_not_block_the_row(self):
        first, _, dead, again = self.play(ON + [TAP, ['destroy', None], COUNTS, TAP])[2:]
        self.assertEqual(first['windows'], 1)
        self.assertEqual((dead['consent'], dead['windows'], dead['saved']), (False, 0, 0))
        self.assertEqual(again['name'], 'fullLogConsent')


class TestBelowAndroid10(_Scenes):
    """No public Downloads there: the header and the end of both parts go to the system sheet as plain text."""

    def test_the_text_has_the_header_and_lines_of_both_parts_and_no_file_is_made(self):
        _, _, _, waited, counts, plain = self.play(ON + [
            ['sdk', 28], TAP, ['q', ['tapButton', SHARE]], ['wait', None], COUNTS, ['plain', None]])[2:]
        self.assertTrue(waited)
        self.assertEqual((counts['saved'], counts['shared'], counts['plain']), (0, 0, 1))
        self.assertEqual(counts['toasts'], ['Collecting the log...'])
        self.assertEqual(plain[0]['title'], ROW)
        text = plain[0]['text']
        self.assertTrue(text.startswith(HEADER + GOLDEN_PART_1 + SEPARATOR + GOLDEN_OLDER_LOG + GOLDEN_NEWER_LOG))
        self.assertLess(len(text), 100_000)

    def test_the_cancelled_window_shares_nothing_there_either(self):
        opened, _, _, counts = self.play(ON + [['sdk', 28], TAP, ['q', ['tapButton', CANCEL]], ['wait', None],
                                               COUNTS])[3:]
        # there was a window to cancel (with no window the answer has no name: the count says so)
        self.assertEqual((opened['windows'], opened.get('name')), (1, 'fullLogConsent'))
        self.assertEqual(counts, NOTHING)


def _inside(inner, outer, slack=0.5):
    return (inner[0] >= outer[0] - slack and inner[1] >= outer[1] - slack
            and inner[0] + inner[2] <= outer[0] + outer[2] + slack
            and inner[1] + inner[3] <= outer[1] + outer[3] + slack)


class TestTheWindowsLayout(_Scenes):
    """The window on a phone: both buttons whole and on the window, «Cancel» at the right edge (where «Yes» of the
    row above is), the text whole or scrolling, at the normal and at the largest text size."""

    SIZES = ((360, 800), (328, 600))
    SCALES = (100, 150)

    def _check(self, d, text):
        cancel, share = d['buttons']
        window = [0, 0] + d['window']
        self.assertTrue(_inside(d['box'], window), d['box'])
        for b in (cancel, share):
            self.assertTrue(_inside(b['box'], d['box']), (b['name'], b['box'], d['box']))
            # its name is whole (on one line or more), inside the button
            self.assertEqual([(t['text'], t['truncated']) for t in b['label']], [(b['text'], False)], b['name'])
            self.assertTrue(_inside(b['label'][0]['box'], b['box']), (b['name'], b['label'][0]['box'], b['box']))
        # Cancel is the first of the row of buttons, which is filled from the right
        self.assertGreaterEqual(cancel['box'][0] + cancel['box'][2], share['box'][0] + share['box'][2])
        if cancel['box'][1] == share['box'][1]:
            self.assertGreater(cancel['box'][0], share['box'][0] + share['box'][2])
        else:
            self.assertLess(cancel['box'][1], share['box'][1])
        body = d['body']
        self.assertEqual([t['text'] for t in body['texts']], [text])
        self.assertFalse(body['texts'][0]['truncated'])
        # the text is whole in its place, or its place scrolls
        self.assertEqual(body['interactive'], body['contentHeight'] > body['box'][3] + 0.5)
        self.assertTrue(_inside(body['box'], d['box']))
        self.assertLessEqual(body['box'][1] + body['box'][3], min(cancel['box'][1], share['box'][1]) + 0.5)
        self.assertEqual([(t['text'], t['truncated']) for t in d['headline']], [(d['title'], False)])

    def test_in_english(self):
        for width, height in self.SIZES:
            for scale in self.SCALES:
                with self.subTest(width=width, height=height, scale=scale):
                    d = self.play(ON + [TAP], width=width, height=height, scale=scale)[-1]
                    self.assertEqual(d['title'], ROW)
                    self._check(d, CONSENT_TEXT)

    def test_in_russian(self):
        locale = self.locale()
        for width, height in self.SIZES:
            for scale in self.SCALES:
                with self.subTest(width=width, height=height, scale=scale):
                    rows, _, _, d = self.play([['switch', True], ['q', ['rows', json.dumps([ROW_RU])]], ['zero', None],
                                               ['q', ['tapRow', ROW_RU]]], width=width, height=height, scale=scale,
                                              language='ru_RU', locale=locale)[0:4]
                    self.assertEqual(d['title'], ROW_RU)
                    self.assertEqual([b['text'] for b in d['buttons']][1], ROW_RU)
                    self._check(d, CONSENT_TEXT_RU)

    def test_the_row_above_puts_yes_where_this_window_puts_cancel(self):
        yes_no, d = self.play(ON + [['q', ['tapRow', ROW_ABOVE]], ['q', ['tapButton', 'No']], TAP])[2::2]
        yes = yes_no['buttons'][0]
        cancel = d['buttons'][0]
        self.assertEqual((yes['text'], cancel['text']), ('Yes', 'Cancel'))
        self.assertEqual(yes['box'][0] + yes['box'][2], cancel['box'][0] + cancel['box'][2])  # the same right edge


# ---------------------------------------------------------------------------------------------------------------------
# Acceptance 4: nothing that can spend is in the log, so it is not in the file.

PASSWORD = 'canary-password-4417'
NEW_PASSWORD = 'canary-new-password-9026'
WRONG_PASSWORD = 'canary-wrong-password-5530'
EXTENSION = 'canary-extension-7731'
SWEPT_KEY = bytes([0x11]) * 32
IMPORTED_KEY = bytes([0x12]) * 32
LATER_KEY = bytes([0x13]) * 32
PROXY_PASSWORD = "canary's \"proxy\" pass\\word, {1}"
WITHDRAW_PATH = 'canarypath5c1e'
WITHDRAW_K1 = 'c0ffee11canary22k1value33'


LOGS_NOTHING = ['export']  # the paths of the capture cell on which the product writes no line to the log


def _forms(secret) -> set:
    """a secret as text could be logged: as it is, in hex, and as Python prints its bytes"""
    data = secret if isinstance(secret, bytes) else secret.encode('utf-8')
    forms = {data.hex(), repr(data)[2:-1]}
    if isinstance(secret, str):
        forms.add(secret)
    return forms


# BR-192 (track trampoline-ui, fix round 1): the rows of the Lightning section of Settings on the phone, in their order:
# those of the base 0c99da18a (its SettingsTab.qml, read there by hand) without «Trampoline routing» - the brief,
# acceptance 1: every other row, the background map catch-up rows and their conditions included, as before.
# (the name, indented: the three rows that depend on the background updates)
LIGHTNING_ROWS = [('Max lightning fees to pay', False), ('Update the network graph in the background', False),
                  ('Update every', True), ('Only on unmetered networks (Wi-Fi)', True), ('Only while charging', True),
                  ('Create recoverable channels', False)]
BACKGROUND = 'Update the network graph in the background'
PADDING = {False: 16, True: 16 + 24}  # m3.space16; m3.space16 + m3.space24 for an indented row (M3Theme, by hand)
LIGHTNING = ['q', ['sectionRows', 'Lightning']]


class TestTheLightningRows(_Scenes):
    """BR-192, acceptance 1: on the phone (the real SettingsTab with isAndroid true, over the real QEConfig of a new
    config: the map on, the background updates on) the Lightning section has the rows of the base without «Trampoline
    routing», in their order, all shown, the three that depend on the background updates indented; a tap on «Update
    the network graph in the background» hides those three, with no window, and a second tap shows them again; off
    Android the four background rows are not shown. The group's note about battery restrictions is not a row (no
    name) and is not listed: its condition, Network.backgroundRestricted, has no object in this scene."""

    def test_the_rows_of_the_base_without_trampoline_and_their_conditions(self):
        on, tapped, off, tapped_again, on_again = self.play(
            [LIGHTNING, ['q', ['tapRow', BACKGROUND]], LIGHTNING, ['q', ['tapRow', BACKGROUND]], LIGHTNING], logs=False)
        # BR-259: the first row is the wallet's «Channel backup» (hidden here: this scene has no wallet with a backup)
        self.assertEqual(('Channel backup', False), (on[0]['headline'], on[0]['visible']))
        on, off, on_again = on[1:], off[1:], on_again[1:]
        self.assertEqual([(r['headline'], r['visible'], r['leftPadding']) for r in on],
                         [(name, True, PADDING[indented]) for name, indented in LIGHTNING_ROWS])
        self.assertEqual((tapped['windows'], tapped_again['windows']), (0, 0))
        self.assertEqual([(r['headline'], r['visible']) for r in off],
                         [(name, shown) for (name, _), shown in zip(LIGHTNING_ROWS,
                                                                    [True, True, False, False, False, True])])
        self.assertEqual(on_again, on)

    def test_off_android_the_background_rows_are_not_shown(self):
        (rows,) = self.play([LIGHTNING], logs=False, android=False)
        self.assertEqual(('Channel backup', False), (rows[0]['headline'], rows[0]['visible']))  # BR-259, hidden here
        rows = rows[1:]
        self.assertEqual([(r['headline'], r['visible']) for r in rows],
                         [(name, shown) for (name, _), shown in zip(LIGHTNING_ROWS,
                                                                    [True, False, False, False, False, True])])


class TestNothingThatCanSpendIsLogged(ElectrumTestCase):
    """The log of the real code on the paths where it handles a secret, captured as the log file gets it (every
    logger, DEBUG, the format of the file). Stand-ins: the daemon and the network of the wizard (the tests' mocks),
    the network of Lightning (the tests' mock), the lookup of coins of a sweep, the answer of a LNURL service.
    Left out: the QML pages themselves (the linter of `console.*` below reads them), hardware wallets and the
    desktop GUI (not in the Android app), TrustedCoin."""

    def setUp(self):
        super().setUp()
        from electrum.logging import file_formatter
        self.config = SimpleConfig({'electrum_path': self.electrum_path})
        self.plugins = Plugins(self.config, gui_name='cmdline')
        lines = self.lines = []

        class Capture(logging.Handler):
            def emit(self, record):
                lines.append(file_formatter.format(record))
        handler = Capture(level=logging.DEBUG)
        logging.getLogger().addHandler(handler)
        self.addCleanup(logging.getLogger().removeHandler, handler)
        self.paths = {}
        self.secrets = {}

    def tearDown(self):
        self.plugins.stop()
        self.plugins.stopped_event.wait()
        super().tearDown()

    def _log(self) -> str:
        return '\n'.join(self.lines) + '\n'

    def _path(self, name: str):
        """the lines logged from here on belong to this path"""
        self.paths[name] = len(self.lines)  # (where the line that names the path is)
        get_logger('electrum.test_full_log').debug(f'path: {name}')

    def _secret(self, name: str, value) -> None:
        self.assertGreaterEqual(len(value), 12, name)
        self.secrets[name] = value

    def _wizard(self, name: str, views: list, password: str):
        from tests.test_wizard import TNewWalletWizard, DaemonMock
        w = TNewWalletWizard(DaemonMock(self.config), self.plugins)
        v = w.start()
        d = {'wallet_name': name}
        v = w.resolve_next(v.view, d)
        for view, data in views:
            self.assertEqual(view, v.view)
            d = v.wizard_data
            d.update(data)
            v = w.resolve_next(v.view, d)
        self.assertEqual('wallet_password', v.view)
        d = v.wizard_data
        d.update({'password': password, 'encrypt': True})
        w.resolve_next(v.view, d)
        path = os.path.join(self.config.get_datadir_wallet_path(), name)
        w.create_storage(path, d)
        return path

    async def test_the_paths_that_handle_a_secret(self):
        from electrum import bitcoin, keystore
        from electrum.daemon import Daemon
        from electrum.mnemonic import Mnemonic
        from electrum.util import InvalidPassword

        # ---- create: a new seed, a password, an encrypted file
        self._path('create')
        new_seed = Mnemonic('en').make_seed(seed_type='segwit')
        self._secret('the new seed', new_seed)
        created = self._wizard('created', [
            ('wallet_type', {'wallet_type': 'standard'}),
            ('keystore_type', {'keystore_type': 'createseed'}),
            ('create_seed', {'seed': new_seed, 'seed_type': 'segwit', 'seed_extend': False, 'seed_variant': 'electrum'}),
            ('confirm_seed', {}),
        ], PASSWORD)
        self._secret('the password', PASSWORD)

        # ---- restore: a seed with an extension
        self._path('restore')
        from electrum.mnemonic import calc_seed_type as seed_type
        OLD_SEED = Mnemonic('en').make_seed(seed_type='segwit')
        words = OLD_SEED.split()
        # the same seed with its last word mistyped (the first of these words that makes it no seed at all)
        BAD_SEED = next(bad for bad in (' '.join(words[:-1] + [w]) for w in ('zoo', 'abandon', 'ability', 'zone'))
                        if seed_type(bad) == '')
        restored = self._wizard('restored', [
            ('wallet_type', {'wallet_type': 'standard'}),
            ('keystore_type', {'keystore_type': 'haveseed'}),
            ('have_seed', {'seed': OLD_SEED, 'seed_type': 'segwit', 'seed_extend': True, 'seed_variant': 'electrum'}),
            ('have_ext', {'seed_extra_words': EXTENSION}),
        ], PASSWORD)
        self._secret('the restored seed', OLD_SEED)
        self._secret('the extension of the seed', EXTENSION)
        self._secret('the root of the restored seed', Mnemonic.mnemonic_to_seed(OLD_SEED, passphrase=EXTENSION))

        # ---- restore: imported private keys
        self._path('restore from keys')
        imported_wif = bitcoin.serialize_privkey(IMPORTED_KEY, True, 'p2wpkh')
        imported = self._wizard('imported', [
            ('wallet_type', {'wallet_type': 'imported'}),
            ('imported', {'private_key_list': imported_wif}),
        ], PASSWORD)
        self._secret('the imported key', IMPORTED_KEY)
        self._secret('the imported key as WIF', imported_wif.split(':')[-1])

        # ---- an invalid seed (one wrong word)
        self._path('invalid seed')
        from tests.test_wizard import TNewWalletWizard, DaemonMock
        valid = TNewWalletWizard(DaemonMock(self.config), self.plugins).validate_seed(BAD_SEED, 'electrum', 'standard')
        self.assertEqual(False, valid[0])
        self._secret('the mistyped seed', BAD_SEED)

        # ---- unlock, and a wrong password
        self._path('unlock')
        with self.assertRaises(InvalidPassword):
            Daemon._load_wallet(restored, password=WRONG_PASSWORD, config=self.config)
        self._secret('the wrong password', WRONG_PASSWORD)
        wallet = Daemon._load_wallet(restored, password=PASSWORD, config=self.config)
        self.assertEqual(True, wallet.has_storage_encryption())
        self._secret('the master private key', wallet.keystore.get_master_private_key(PASSWORD))

        # ---- start Lightning
        self._path('lightning')
        from tests.lnhelpers import MockNetwork
        self.assertIsNotNone(wallet.lnworker)  # (the wizard made the wallet with its Lightning keys)
        self._secret('the key of the Lightning wallet', wallet.db.get('lightning_xprv'))
        self._secret('the key of the node', wallet.lnworker.node_keypair.privkey)
        wallet.lnworker.start_network(MockNetwork(config=self.config))
        await asyncio.sleep(0.3)
        await wallet.lnworker.stop()
        self.assertIn(' | lnworker.LNWallet.[restored] | starting taskgroup.', self._log())

        # ---- export of a private key (what the address page asks the wallet for)
        self._path('export')
        address = wallet.get_receiving_addresses()[0]
        exported = wallet.export_private_key(address, PASSWORD)
        self.assertTrue(bitcoin.is_private_key(exported))
        self._secret('the exported key', exported.split(':')[-1])
        self._secret('the exported key, raw', bitcoin.deserialize_privkey(exported)[1])

        # ---- change of the password
        self._path('change password')
        wallet.update_password(PASSWORD, NEW_PASSWORD, encrypt_storage=True)
        wallet.check_password(NEW_PASSWORD)
        self._secret('the new password', NEW_PASSWORD)

        # ---- import of keys into a wallet, a valid and an invalid one
        self._path('import')
        keys = Daemon._load_wallet(imported, password=PASSWORD, config=self.config)
        later_wif = bitcoin.serialize_privkey(LATER_KEY, True, 'p2wpkh')
        broken_wif = later_wif[:-1] + ('1' if later_wif[-1] != '1' else '2')
        good, bad = keys.import_private_keys([later_wif, broken_wif], PASSWORD)
        self.assertEqual((1, 1), (len(good), len(bad)))
        self._secret('the key imported later', LATER_KEY)
        self._secret('the key imported later as WIF', later_wif.split(':')[-1])
        self._secret('the mistyped key', broken_wif.split(':')[-1])

        # ---- sweep (the page of the sweep, QETxSweepFinalizer), with a valid and with an invalid key
        self._path('sweep')
        from electrum.gui.qml.qetxfinalizer import QETxSweepFinalizer
        from electrum.transaction import PartialTxInput, TxOutpoint

        async def one_coin(*, inputs, network, script_descriptor, imax):
            inputs.append(PartialTxInput(prevout=TxOutpoint(txid=bytes(32), out_idx=0)))

        class Sweeping:  # the wallet of the page: only its network, which runs the lookup
            class wallet:
                class network:
                    @staticmethod
                    def run_from_another_thread(coro):
                        return asyncio.run(coro)

        swept_wif = bitcoin.serialize_privkey(SWEPT_KEY, True, 'p2wpkh')
        for text in (swept_wif, swept_wif[:-1] + ('1' if swept_wif[-1] != '1' else '2')):
            finalizer = QETxSweepFinalizer()
            finalizer._wallet = Sweeping
            before = threading.active_count()
            with mock.patch('electrum.wallet._append_utxos_to_inputs', one_coin), \
                    mock.patch.object(QETxSweepFinalizer, 'update', lambda self: None):
                # (the mistyped key is no key: the page takes the text, finds no key in it and logs nothing)
                finalizer.privateKeys = text
                for _ in range(200):
                    if threading.active_count() <= before:
                        break
                    await asyncio.sleep(0.02)
        self.assertIn(' | gui.qml.qetxfinalizer | sweep: 1 inputs found', self._log())
        self._secret('the swept key', SWEPT_KEY)
        self._secret('the swept key as WIF', swept_wif.split(':')[-1])
        self._secret('the mistyped swept key', swept_wif[:-1].split(':')[-1])

        # ---- every secret, in every form, is absent from the log; and every path did log
        log = self._log()
        found = [(name, form) for name, secret in self.secrets.items() for form in sorted(_forms(secret))
                 if form.lower() in log.lower()]
        self.assertEqual([], [name for name, _form in found])
        self.assertEqual(21, len(self.secrets))  # (every `_secret` above was reached)
        # the lines of a path: from the line that names it to the line that names the next one, both left out
        marks = sorted(self.paths.values()) + [len(self.lines)]
        logged = {name: marks[marks.index(mark) + 1] - mark - 1 for name, mark in self.paths.items()}
        print('lines logged by each path:', logged)
        self.assertEqual(10, len(logged))
        # the paths that log NOTHING, by name: the export of a key (wallet.export_private_key has no logger call).
        # The day one of them logs a line, this list is red: read what the line prints
        self.assertEqual(LOGS_NOTHING, [name for name, count in logged.items() if count == 0])
        for control in (' | wizard | wizard stack:', ' | mnemonic.Mnemonic | make_seed. prefix:',
                        ' | wizard | seed verified: False', 'creating keystore from electrum seed'):
            self.assertIn(control, log)
        # the capture is that of the file: a secret logged by the code under it would be found
        get_logger('electrum.gui.qml.qetxfinalizer').debug(f'txins {([], {b"k": SWEPT_KEY})!r}')
        self.assertIn(repr(SWEPT_KEY)[2:-1], self._log())

    async def test_what_is_logged_of_a_lnurl_withdrawal_and_of_a_proxy_is_cut_out_of_the_file(self):
        from electrum.lnurl import encode_lnurl
        from electrum.logging import mark_secrets_in_full_log
        from electrum.payment_identifier import PaymentIdentifier, PaymentIdentifierState
        from tests.test_wizard import DaemonMock
        from electrum.wizard import ServerConnectWizard

        # ---- a LNURL-withdraw link, opened: the service answers with its callback and k1
        link = encode_lnurl(f'https://service.example/w/{WITHDRAW_PATH}?t=1')
        answer = json.dumps({'tag': 'withdrawRequest', 'callback': f'https://service.example/cb/{WITHDRAW_PATH}',
                             'k1': WITHDRAW_K1, 'minWithdrawable': 1000, 'maxWithdrawable': 2000,
                             'defaultDescription': 'gift'})
        done = asyncio.Event()

        async def service(method, url, **kwargs):
            return answer
        pi = PaymentIdentifier(None, 'lightning:' + link)
        self.assertEqual(PaymentIdentifierState.NEED_RESOLVE, pi.state)
        with mock.patch('electrum.network.Network.async_send_http_on_proxy', service):
            await pi._do_resolve(on_finished=lambda _pi: done.set())
        self.assertEqual(PaymentIdentifierState.LNURLW_FINALIZE, pi.state)
        get_logger('electrum.gui.qml.qeapp').debug(f'received intent: {"lightning:" + link!r}')  # as qeapp.py logs it

        # ... and the first request refused by the service (the link as plain https in the error)
        async def refusing(method, url, **kwargs):
            import aiohttp
            raise aiohttp.ClientResponseError(mock.Mock(real_url=url), (), status=503, message='Service Unavailable')
        pi = PaymentIdentifier(None, 'lightning:' + link)
        with mock.patch('electrum.network.Network.async_send_http_on_proxy', refusing):
            await pi._do_resolve(on_finished=lambda _pi: None)
        self.assertEqual(PaymentIdentifierState.ERROR, pi.state)

        # ---- the wizard of the network, with a proxy that has a password
        w = ServerConnectWizard(DaemonMock(self.config))
        v = w.start()
        d = {'autoconnect': False, 'want_proxy': True}
        v = w.resolve_next(v.view, d)
        d.update({'proxy': {'enabled': True, 'mode': 'socks5', 'host': 'proxy.example', 'port': '9050',
                            'user': 'bob', 'password': PROXY_PASSWORD}})
        v = w.resolve_next(v.view, d)
        d.update({'server': 'electrum.example:50002:s'})
        w.resolve_next(v.view, d)

        log = self._log()
        # the controls: these lines are logged today, with the secrets in them (the writers are not this track's)
        for control in (f" | payment_identifier.PaymentIdentifier | LNURL data: LNURL3Data(callback_url="
                        f"'https://service.example/cb/{WITHDRAW_PATH}', k1='{WITHDRAW_K1}'",
                        f"url='https://service.example/w/{WITHDRAW_PATH}?t=1'",
                        ' | wizard | configuring proxy: {', ' | wizard | configuring server: {',
                        "'password': " + repr(PROXY_PASSWORD)):
            self.assertIn(control, log)
        self.assertEqual(2, log.count(repr(PROXY_PASSWORD)))  # the two lines above (this way has no third)
        file = mark_secrets_in_full_log(log)
        for name, secret in (('the link', link), ('the path of the link', WITHDRAW_PATH), ('k1', WITHDRAW_K1),
                             ('the password of the proxy', PROXY_PASSWORD),
                             ('the password, as Python prints it', repr(PROXY_PASSWORD)[1:-1])):
            with self.subTest(secret=name):
                self.assertNotIn(secret.lower(), file.lower())
        self.assertIn("callback_url='https://service.example/<lnurl removed>', k1=<lnurl secret removed>", file)
        self.assertEqual(2, file.count("'user': 'bob', 'password': '<password removed>'"))
        self.assertIn("received intent: '<lnurl removed>'", file)


# ---------------------------------------------------------------------------------------------------------------------
# linters: they read product files as text. A writer of the log that is not on a reviewed list is red: read what it
# prints, then add it (or fix it).

_NAMES_A_SECRET = re.compile(
    r'keypairs|_txins|privkey|private_key|seed|mnemonic|password|passphrase|xprv|wif|secret|preimage|wizard_data'
    r'|(?<![a-z0-9])k1(?![a-z0-9])', re.I)
_LOG_METHODS = {'debug', 'info', 'warning', 'warn', 'error', 'exception', 'critical', 'log'}
_NOT_IN_THE_APP = ('electrum/gui/qt/', 'electrum/gui/text', 'electrum/gui/stdio')

# logger calls that name something of a secret: what each prints
REVIEWED_NAMES = {
    "electrum/gui/qml/qebitcoin.py :: self._logger.debug('generating seed of type ' + str(seed_type))": 'the type',
    "electrum/gui/qml/qedaemon.py :: self._logger.info(f'use single password: {self._use_single_password}')": 'a flag',
    "electrum/gui/qml/qetxfinalizer.py :: self._logger.debug(f'sweep: {len(self._txins[0])} inputs found')":
        'a number (BR-95: it printed the keys)',
    'electrum/lnpeer.py :: self.logger.error( f"channel_reestablish ({chan.get_id_for_log()}): " f"(DLP) local PCS '
    'mismatch: {our_pcs.hex()} != {their_claim_of_our_last_per_commitment_secret.hex()}")':
        'the secret of a commitment we already revoked, which the peer has',
    "electrum/lnworker.py :: self.logger.info('asking dns seed \"{}\" for ln peers'.format(dns_seed))": 'a host',
    "electrum/lnworker.py :: self.logger.info(f'failed querying (1) dns seed \"{dns_seed}\" for ln peers: {repr(e)}')":
        'a host',
    'electrum/lnworker.py :: self.logger.debug( f"maybe_forward_trampoline. PaymentFailure for {payment_hash.hex()=}, '
    '{payment_secret.hex()=}: {e!r}")': 'the payment secret of a payment we forward: no key of ours',
    "electrum/lnworker.py :: self.logger.info(f'failed querying (2) dns seed \"{dns_seed}\" for ln peers: {repr(e)}')":
        'a host',
    'electrum/plugins/trezor/clientbase.py :: self.logger.info(f"Opened {self._session} '
    '({features.passphrase_protection=}, on_device={passphrase is PassphraseSetting.ON_DEVICE})")':
        'two flags: whether the device asks for a passphrase, and where it is typed',
    "electrum/submarine_swaps.py :: self.logger.info(f'found preimage: {public_preimage.hex()}')":
        'a preimage that is already public on the chain',
    "electrum/wizard.py :: self._logger.debug('creating keystore from %s seed' % data['seed_type'])":
        'the type of the seed',
    "electrum/wizard.py :: self._logger.debug(f'seed verified: {seed_valid}, type={seed_type!r}, "
    "validation_message={validation_message}')": 'the verdict and the type',
    "electrum/wizard.py :: self._logger.debug(f'configuring server: {wizard_data!r}')":
        'the data of the network wizard, the password of a proxy in it: cut out of the full file',
    "electrum/wizard.py :: self._logger.debug(f'enabling autoconnect: {wizard_data!r}')": 'the same',
    "electrum/wizard.py :: self._logger.warn('failed to parse server %s' % wizard_data.get('server', ''))": 'a server',
}

# logger calls of the QML backend, the wizard, the wallet and the keystore that print a whole object
_WHOLE_OBJECT_FILES = ('electrum/wizard.py', 'electrum/wallet.py', 'electrum/keystore.py')
REVIEWED_WHOLE_OBJECTS = {
    "electrum/gui/qml/auth.py :: self._auth_logger.error(f'Error executing wrapped function: {repr(e)}')": 'an error',
    "electrum/gui/qml/auth.py :: self._auth_logger.error(f'Error executing reject function: {repr(e)}')": 'an error',
    'electrum/gui/qml/qeaddresslistmodel.py :: self._logger.debug(repr(modelitem))': 'an address and its balance',
    "electrum/gui/qml/qeaddresslistmodel.py :: self._logger.debug(f'set frozen to {freeze} for {items!r}')":
        'addresses',
    "electrum/gui/qml/qeapp.py :: self.logger.debug(f'sending push notification to OS: "
    "message={_plain_for_log(message)!r}')":
        'the text of a notification (its amounts plain, BR-101)',
    # BR-108: TxNotifier's two lines of a message of new transactions
    "electrum/gui/qml/qeapp.py :: self.logger.info(f'notified in the background: {_plain_for_log(message)!r}')":
        'the text of a notification (its amounts plain, BR-101)',
    "electrum/gui/qml/qeapp.py :: self.logger.info(f'not notified in the background, kept for the app in front: "
    "{_plain_for_log(message)!r}')":
        'the text of a notification (its amounts plain, BR-101)',
    "electrum/gui/qml/qeapp.py :: self.logger.debug(f'requesting {permissionFqcn=}')": 'a permission',
    "electrum/gui/qml/qeapp.py :: self.logger.debug(f'on_request_permissions_result, len={len(permissions)}, "
    "p={repr(permissions)}, g={repr(grant_results)}')": 'permissions',
    "electrum/gui/qml/qeapp.py :: self.logger.debug(f'received intent: {repr(data)}')":
        'the link the app was opened with; a LNURL link is cut out of the full file',
    'electrum/gui/qml/qeapp.py :: self.logger.debug(f"_getSystemBarHeight: {height=}, {height_dp=}, {bar_type=}")':
        'numbers',
    'electrum/gui/qml/qeapp.py :: self.logger.error(repr(e))': 'an error',
    "electrum/gui/qml/qeapp.py :: self.logger.error(f'unable to bind intent: {repr(e)}')": 'an error',
    "electrum/gui/qml/qeapp.py :: self.logger.warning(f'systemFontScale: cannot read the font scale: {e!r}')":
        'an error',
    'electrum/gui/qml/qeapp.py :: self.logger.debug(f"{bar_type} fallback due to: {e!r}")': 'an error',
    'electrum/gui/qml/qebiometrics.py :: _logger.debug(f"_start_activity: {action.value}, {len(data)=}")': 'a length',
    'electrum/gui/qml/qebiometrics.py :: _logger.error(f"biometric auth failed: {action=}, {resultCode=}")': 'codes',
    "electrum/gui/qml/qebip39recovery.py :: self._logger.debug(f'addAccount {account!r}')":
        'a derivation path and a script type',
    'electrum/gui/qml/qechanneldetails.py :: self._logger.exception("Could not close channel: " + repr(e))': 'an error',
    "electrum/gui/qml/qechannelopener.py :: self._logger.debug(f'Connect String: {self._connect_str!r}')":
        'a node and its host',
    "electrum/gui/qml/qechannelopener.py :: self._logger.debug(f'checking if {self._connect_str=!r} is valid')":
        'a node and its host',
    "electrum/gui/qml/qechannelopener.py :: self._logger.debug(f'invalid connect_str. {e!r}')": 'an error',
    "electrum/gui/qml/qeconfig.py :: self._logger.warning(f'm3TextScale: not one of {self.M3_TEXT_SCALES}: "
    "{text_scale!r}, ignored')": 'a setting',
    "electrum/gui/qml/qeconfig.py :: self._logger.warning(f'm3IconTheme: not the name of a theme: {icon_theme!r}, "
    "ignored')": 'a setting',
    "electrum/gui/qml/qeinvoice.py :: self._logger.debug(f'set new override amount {repr(new_amount)}')": 'an amount',
    "electrum/gui/qml/qeinvoice.py :: self._logger.debug(f'invoice from key {key}: {repr(invoice)}')": 'an invoice',
    'electrum/gui/qml/qeinvoice.py :: self._logger.debug(repr(invoice))': 'an invoice',
    "electrum/gui/qml/qeinvoice.py :: self._logger.debug(f'{repr(lnurldata)}')": 'what a LNURL-pay service answered',
    "electrum/gui/qml/qeinvoice.py :: self._logger.debug(f'{repr(self._lnurlData)}')": 'the same',
    "electrum/gui/qml/qeinvoice.py :: self._logger.debug(f'{repr(invoice)}')": 'an invoice',
    "electrum/gui/qml/qeinvoicelistmodel.py :: self._logger.error(f'{repr(e)}')": 'an error',
    "electrum/gui/qml/qerequestdetails.py :: self._logger.debug(f'requesting lnurlw: {repr(self._lnurlData)}')":
        'the callback and k1 of a withdrawal: cut out of the full file',
    'electrum/gui/qml/qetxdetails.py :: self._logger.debug(repr(txinfo))': 'a transaction',
    'electrum/gui/qml/qetxdetails.py :: self._logger.error(repr(e))': 'an error',
    "electrum/gui/qml/qewallet.py :: self._logger.error(f'{e!r}')": 'an error',
    'electrum/gui/qml/qewallet.py :: self._logger.exception(repr(e))': 'an error',
    "electrum/gui/qml/qewallet.py :: self._logger.debug(f'could not import channel backup: {repr(e)}')": 'an error',
    'electrum/gui/qml/qewallet.py :: self._logger.error(repr(e))': 'an error',
    "electrum/gui/qml/qewallet.py :: self._logger.error(f'pay_invoice failed! {e!r}')": 'an error',
    'electrum/gui/qml/qewizard.py :: self._logger.debug(f"createStorage errored: {e!r}", exc_info=True)': 'an error',
    'electrum/gui/qml/qewizard.py :: self._logger.exception(f"createStorage errored: {e!r}")': 'an error',
    "electrum/wallet.py :: self.logger.info(f'we should keep a reserve: {to_be_spent_sat=}, {amount_in_wallet=}')":
        'amounts',
    'electrum/wallet.py :: self.logger.warning(f"transaction {txid=} has negative {fee=}")': 'a transaction',
    "electrum/wizard.py :: self._logger.debug(f'seed verified: {seed_valid}, type={seed_type!r}, "
    "validation_message={validation_message}')": 'the verdict and the type',
    "electrum/wizard.py :: self._logger.debug(f'configuring proxy: {proxy_settings!r}')":
        'the proxy with its password: cut out of the full file',
    "electrum/wizard.py :: self._logger.debug(f'configuring server: {wizard_data!r}')": 'the same data',
    "electrum/wizard.py :: self._logger.debug(f'enabling autoconnect: {wizard_data!r}')": 'the same data',
    'electrum/wizard.py :: self._logger.debug(repr(nv))':
        'what a handler of the wizard answers: the name of the next view (every handler answers a text today)',
}

# console.* of the Material 3 QML with an argument that is not a literal
REVIEWED_CONSOLE = {
    'components_m3/ExceptionDialog.qml': ["console.log('traceback: ' + crashData.traceback.stack)"],
    'components_m3/InvoicePage.qml':
        ["console.log('amountOverride satsIntChanged, sats=' + invoice.amountOverride.satsInt)"],
    'components_m3/LoadingWalletDialog.qml': ["console.log('daemon loading ' + Daemon.loading)"],
    'components_m3/OpenWalletDialog.qml':
        ["console.log('could not unlock recent wallet, falling back to: ' + wallet_paths[0])"],
    'components_m3/PaymentFlow.qml': [
        "console.log('M3: cannot load ' + url + ': ' + component.errorString())",
        "console.log('M3: scanRecipient: the page of the scan is gone: ' + e)",
        'console.log("Unsupported LNURL type:", invoiceParser.invoiceType)',
        'console.log(error)',
        'console.log("WalletMainView completed: ", Daemon.currentWallet.name)'],
    'components_m3/main.qml': [
        "console.log('M3: cannot load ' + url + ': ' + component.errorString())",
        "console.log('M3: ' + name + ' not shown: the page it was to replace is gone')",
        "console.log('M3: the stack refused ' + name + ' again, not shown')",
        "console.log('M3: the stack is busy, ' + name + ' is asked again after this event')",
        "console.log('M3: cannot create the page of ' + component.url + ' (see the error above)')",
        "console.log('M3: cannot create the page of ' + component.url + ' (see the error above)')",
        "console.log('M3: the stack refused ' + item_url + ' again, not shown')",
        "console.log('M3: the stack is busy, ' + item_url + ' is asked again after this event')",
        'console.log("Biometric auth failed: " + error)',
        "console.log('plugin ' + name + ' loaded')",
        "console.log('M3: no Material 3 QML (qml_m3/' + loader + ') for plugin ' + name + ', its QML is not loaded')",
        "console.log('Could not find/parse PluginLoader for plugin ' + name)",
        'console.log(comp.errorString())',
        "console.log('uri received (main): ' + uri)",  # a LNURL link in it is cut out of the full file
        "console.log('auth using method ' + method)",
        "console.log('unknown auth method ' + method)",
        'console.log( "richtext_sanity_label failed check: expected PlainText, " + "got " + '
        'richtext_sanity_label.textFormat + ". Exiting...")'],
    'components_m3/wizard/Wizard.qml': [
        "console.warn('M3 wizard: no Material 3 page for ' + name)",
        'console.log(comp.errorString())',
        "console.warn('M3 wizard: cannot create the page ' + url)",
        "console.log('next view: ' + newview.view)"],
    'components_m3/controls/M3Icon.qml':
        ["console.warn('M3Icon: no icon named \"' + _missing + '\" in the catalogue')"],
    'components_m3/controls/M3QRScan.qml': ["console.log('camera error: ' + errorString)"],
    'plugins/psbt_nostr/qml_m3/main.qml': ["console.log('label:' + label)", "console.log('tx:' + tx)"],
}


def _python_files(under: str):
    for base, _dirs, files in os.walk(os.path.join(ROOT, under)):
        for name in sorted(files):
            rel = os.path.relpath(os.path.join(base, name), ROOT).replace(os.sep, '/')
            if name.endswith('.py') and not rel.startswith(_NOT_IN_THE_APP):
                yield rel


def _logger_calls(rel: str):
    with open(os.path.join(ROOT, rel), encoding='utf-8') as f:
        source = f.read()
    for node in ast.walk(ast.parse(source)):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in _LOG_METHODS
                and 'log' in ast.unparse(node.func.value).lower()):
            yield node, ' '.join(ast.get_source_segment(source, node).split())


def _names_a_secret(call: ast.Call) -> bool:
    """whether an argument of the call names a secret: by a name, by an attribute, or by the text key of a
    subscript or of a `.get()` (data['seed'], data.get('seed'))"""
    for argument in call.args + [k.value for k in call.keywords]:
        for node in ast.walk(argument):
            name = node.id if isinstance(node, ast.Name) else node.attr if isinstance(node, ast.Attribute) else ''
            if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant):
                name = node.slice.value
            elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == 'get'
                    and node.args and isinstance(node.args[0], ast.Constant)):
                name = node.args[0].value
            if isinstance(name, str) and _NAMES_A_SECRET.search(name):
                return True
    return False


def _prints_a_whole_object(call: ast.Call) -> bool:
    for node in ast.walk(call):
        if isinstance(node, ast.FormattedValue) and node.conversion == ord('r') \
                and not isinstance(node.value, ast.Constant):
            return True
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == 'repr':
            return True
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and '%r' in node.value:
            return True
    return False


def _console_calls(text: str):
    """every console.log/warn/... and every print() (the same writer under its other name) of a QML text that is not
    in a comment, with its arguments"""
    code = '\n'.join('' if line.lstrip().startswith('//') else line for line in text.splitlines())
    for m in re.finditer(r'(?:console\.(?:log|warn|error|info|debug)|(?<![\w.$])print)\(', code):
        depth, end = 1, m.end()
        while depth and end < len(code):
            c = code[end]
            if c in '\'"':  # a text: to its closing quote
                end += 1
                while end < len(code) and code[end] != c:
                    end += 2 if code[end] == '\\' else 1
            depth += {'(': 1, ')': -1}.get(c, 0)
            end += 1
        yield ' '.join(code[m.start():end].split()), ' '.join(code[m.end():end - 1].split())


class TestWritersOfSecrets(unittest.TestCase):
    """linter: the writers of the log that could print a secret are the ones a person has read."""

    def test_the_logger_calls_that_name_a_secret_are_the_reviewed_ones(self):
        """linter"""
        read, found = 0, []
        for rel in sorted(_python_files('electrum')):
            for call, text in _logger_calls(rel):
                read += 1
                if _names_a_secret(call):
                    found.append(f'{rel} :: {text}')
        print('logger calls read:', read, '- naming a secret:', len(found))
        self.assertGreater(read, 0)
        self.assertEqual(sorted(REVIEWED_NAMES), sorted(found))
        # what the scan sees: a secret named by a variable, by an attribute, by the key of a subscript or of a .get()
        seen = {text: _names_a_secret(ast.parse(text).body[0].value) for text in (
            "log.debug(f'importing {private_key}')", "log.debug('exported ' + wif)", "log.info(f'{self.mnemonic}')",
            "log.info('with %s', passphrase)", "log.debug(f'creating storage: {data[\"seed\"]}')",
            "log.debug('creating storage: ' + data.get('seed', ''))", "log.debug(f'{data[\"wallet_name\"]} {n}')",
            "log.debug(f'{d.get(\"server\")}')")}
        self.assertEqual([True, True, True, True, True, True, False, False], list(seen.values()))

    def test_the_logger_calls_that_print_a_whole_object_are_the_reviewed_ones(self):
        """linter"""
        found = []
        for rel in sorted(list(_python_files('electrum/gui/qml')) + list(_WHOLE_OBJECT_FILES)):
            for call, text in _logger_calls(rel):
                if _prints_a_whole_object(call):
                    found.append(f'{rel} :: {text}')
        print('logger calls printing a whole object:', len(found))
        self.assertEqual(sorted(set(REVIEWED_WHOLE_OBJECTS)), sorted(set(found)))
        # the line that printed the private keys of a sweep is this kind of line: the scan sees it
        tree = ast.parse("self._logger.debug(f'txins {self._txins!r}')")
        self.assertTrue(_prints_a_whole_object(tree.body[0].value))
        self.assertTrue(_names_a_secret(tree.body[0].value))

    def test_what_the_qml_prints_with_a_value_in_it_is_reviewed(self):
        """linter"""
        qml = os.path.join(ROOT, 'electrum', 'gui', 'qml')
        plugins = os.path.join(ROOT, 'electrum', 'plugins')
        places = [(os.path.join(qml, 'components_m3'), 'components_m3')]
        places += [(os.path.join(plugins, p, 'qml_m3'), f'plugins/{p}/qml_m3') for p in sorted(os.listdir(plugins))
                   if os.path.isdir(os.path.join(plugins, p, 'qml_m3'))]
        found, files = {}, 0
        for directory, shown in places:
            for base, _dirs, names in os.walk(directory):
                for name in sorted(n for n in names if n.endswith('.qml')):
                    files += 1
                    with open(os.path.join(base, name), encoding='utf-8') as f:
                        text = f.read()
                    rel = shown + '/' + os.path.relpath(os.path.join(base, name), directory).replace(os.sep, '/')
                    for call, arguments in _console_calls(text):
                        if not re.fullmatch(r"""'[^'\\]*'|"[^"\\]*\"""", arguments):
                            found.setdefault(rel, []).append(call)
        print('QML files read:', files, '- console calls with a value:', sum(len(v) for v in found.values()))
        self.assertGreater(files, 0)
        self.assertEqual(REVIEWED_CONSOLE, found)
        # what the scan sees: a commented call is not one, a call over two lines is
        self.assertEqual([("console.log('a ' + b, c)", "'a ' + b, c")],
                         list(_console_calls("// console.log('wizard data is now :' + JSON.stringify(d))\n"
                                             "x: console.log('a ' + b,\n    c)\n")))
        # ... and print() is, but not a method or a function whose name only ends so
        self.assertEqual([("print('x' + JSON.stringify(wizard_data))", "'x' + JSON.stringify(wizard_data)")],
                         list(_console_calls("onClicked: { print('x' + JSON.stringify(wizard_data)); doc.print(a); "
                                             "footprint(b) }\n// print(c)\n")))


