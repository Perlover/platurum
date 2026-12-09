"""Platurum, BR-333 (brief batch-528): the REAL ChannelDetailsPage.qml when the slot refuses «Delete channel» — the page
stays and the list's row stays; when the slot deletes, the page goes back and the row is removed, as before.

Behaviour (real objects; the expected values are literals written here by hand): the scene of
test_qml_channel_page_scroll.py (offscreen Qt in a subprocess, the stand-in of the org.electrum type ChannelDetails,
Config, Daemon, the window's `app`) with three additions: the stand-in's deleteChannel() answers what the cell gives
(False: refused, True: deleted) and records its call; the current wallet's historyModel and channelModel record what the
page asks of them; the window has `app.stack` (its pops counted) and `app.messageDialog` (the REAL MessageDialog.qml, as
main.qml makes it). The page's deleteChannel() — what its menu item «Delete channel» calls — opens «Are you sure?», the
scene accepts it (the dialog's doAccept(), what its «Yes» button calls), and reads what the page did.
"""
import json
import os
import subprocess
import sys
import unittest

from . import test_qml_channel_page_scroll as _scroll

ROOT = _scroll.ROOT
M3 = _scroll.M3


def _patch(src, old, new):
    if src.count(old) != 1:
        raise AssertionError('the scene of test_qml_channel_page_scroll.py changed: %r' % old[:60])
    return src.replace(old, new)


def _driver():
    d = _scroll._DRIVER
    d = _patch(d, "    ns['deleteChannel'] = pyqtSlot(result=bool, name='deleteChannel')(lambda self: False)",
               "    ns['deleteChannel'] = pyqtSlot(result=bool, name='deleteChannel')(lambda self: _deletes())")
    d = _patch(d, "class Wallet(QObject):\n", r'''CALLS = []
ANSWER = sys.argv[3] == 'deleted'


def _deletes():
    CALLS.append('deleteChannel')
    return ANSWER


class Model(QObject):
    @pyqtSlot(bool)
    def initModel(self, force): CALLS.append('initModel')
    @pyqtSlot(str)
    def removeChannel(self, cid): CALLS.append('removeChannel ' + cid)


class Wallet(QObject):
    def __init__(self):
        super().__init__()
        self._h, self._c = Model(), Model()
    @pyqtProperty(QObject, constant=True)
    def historyModel(self): return self._h
    @pyqtProperty(QObject, constant=True)
    def channelModel(self): return self._c
''')
    # the dialogs' parent as main.qml makes it: a child of the window, moved into the overlay (a dialog whose parent
    # is not in the window never opens)
    d = _patch(d, "    property Item keyboardFreeZone: Item { property string state: '' }\n",
               "    property alias keyboardFreeZone: _kfz\n"
               "    Item { id: _kfz; parent: Overlay.overlay; width: parent.width; height: parent.height;"
               " property string state: '' }\n"
               "    property int pops: 0\n"
               "    property var stack: ({ pop: function() { app.pops++ } })\n"
               "    property var lastDialog: null\n"
               "    property Component messageDialog: Component {\n"
               "        MessageDialog { onClosed: destroy(); Component.onCompleted: app.lastDialog = this }\n"
               "    }\n"
               "    function pressDelete() { page.deleteChannel() }\n"
               "    function acceptDialog() {\n"
               "        var d = app.lastDialog\n"
               "        var r = { opened: d ? d.opened === true : null, title: d ? '' + d.title : '' }\n"
               "        if (d) d.doAccept()\n"
               "        return JSON.stringify(r)\n"
               "    }\n"
               "    function after() { return JSON.stringify({ pops: app.pops, dialogsLeft: activeDialogs.length }) }\n")
    head, sep, _tail = d.partition('spin(500)\nm = w.measure()')
    if not sep:
        raise AssertionError('the scene of test_qml_channel_page_scroll.py changed: its run')
    return head + r'''spin(500)
w.pressDelete()
spin(500)
r = json.loads(w.acceptDialog())
spin(500)
r.update(json.loads(w.after()))
r['calls'] = CALLS
r['said'] = said[-20:]
print('JSON ' + json.dumps(r), flush=True)
os._exit(0)
'''


def run(answer):
    env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
    proc = subprocess.run([sys.executable, '-c', _driver(), M3, ROOT, answer], capture_output=True, text=True,
                          env=env, timeout=300, cwd=ROOT)
    lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
    if not lines:
        raise AssertionError(f'scene failed (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-3000:]}')
    out = json.loads(lines[-1][5:])
    if 'error' in out:
        raise AssertionError('scene did not load: %r' % (out['error'],))
    return out


class TestTheChannelPageAfterDelete(unittest.TestCase):

    def test_refused_the_page_and_the_row_stay(self):
        out = run('refused')
        self.assertEqual({'opened': True, 'title': 'Are you sure?', 'pops': 0, 'dialogsLeft': 0,
                          'calls': ['deleteChannel'], 'said': []}, out)

    def test_deleted_back_to_the_list_and_the_row_removed(self):
        out = run('deleted')
        self.assertEqual({'opened': True, 'title': 'Are you sure?', 'pops': 1, 'dialogsLeft': 0,
                          'calls': ['deleteChannel', 'initModel', 'removeChannel ab'], 'said': []}, out)


if __name__ == '__main__':
    unittest.main()
