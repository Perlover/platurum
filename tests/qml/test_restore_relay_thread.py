"""Re-reviewer 1 probe T (fix round 1, B F1 — the half of the `_Relay` remedy no cell measures): what a worker thread
of QEChannelBackupRestore hands back (the read text, each request's outcome, a core event) is delivered on the
APPLICATION's thread — the thread that deletes the object, where the alive check means something, and the only
thread that may run the import (the db refuses a write from a daemon thread) and touch what QML reads. The REAL
object made by QML as the page makes it, its REAL reading / request threads and its core-event callback (from a
second thread); the page stays alive. Under the relay's QueuedConnection → DirectConnection the crash cell, reviewer
B's scene and the track's cells stay green (0 red of 166); this one goes red."""
import os
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

_SCRIPT = r'''
import os, sys, threading, time, types
sys.path.insert(0, os.getcwd())
from PyQt6.QtCore import QUrl, QEventLoop, QCoreApplication
from PyQt6.QtGui import QGuiApplication
from PyQt6.QtQml import QQmlComponent, QQmlEngine, qmlRegisterType
from electrum.gui.qml.qechannelrestore import QEChannelBackupRestore
from electrum.gui.qml import qechannelrestore as _crm
MADE = []
_relay_init = _crm._Relay.__init__
def _made(self):
    _relay_init(self)
    MADE.append(threading.current_thread().name)
_crm._Relay.__init__ = _made   # only records on which thread a relay is made

C1, C2 = b'\x01' * 32, b'\x02' * 32
SEEN = []

class Network:
    def run_from_another_thread(self, coro):
        coro.close()

class Coro:
    def close(self):
        pass

class LW:
    def __init__(self):
        self.wallet = types.SimpleNamespace(network=Network(), storage=None)
        self.channel_backups = {}
    def request_force_close(self, cid):
        return Coro()

class Docs:
    def read(self, uri, n):
        return b'channel_backup:AAAA'
    def thread_done(self):
        pass

app = QGuiApplication(sys.argv[:1])
OBJ = []
_orig_init = QEChannelBackupRestore.__init__
def _init(self, parent=None):
    _orig_init(self, parent)
    OBJ.append(self)
QEChannelBackupRestore.__init__ = _init   # only to get hold of the instance QML makes (the type is unchanged)
qmlRegisterType(QEChannelBackupRestore, 'org.electrum', 1, 0, 'ChannelBackupRestore')
engine = QQmlEngine()
c = QQmlComponent(engine)
c.setData(b'import QtQuick\nimport org.electrum 1.0\nItem { ChannelBackupRestore { objectName: "r" } }', QUrl.fromLocalFile('/tmp/rr1-page.qml'))
page = c.create()
assert page is not None, c.errorString()
r = OBJ[-1]
lw = LW()
wallet_obj = types.SimpleNamespace(lnworker=lw, storage=None)
r._wallet = types.SimpleNamespace(wallet=wallet_obj, channelBackup=types.SimpleNamespace(documents=Docs()))
r.requestable = lambda: [C1, C2]
r._node_of = lambda cid: cid
main = threading.current_thread()
# what the relay calls, recorded with the thread it runs on (the instance attributes win over the class's methods)
r._on_text_read = lambda *a: SEEN.append(('text', threading.current_thread() is main))
r._on_request_done = lambda cid, st: SEEN.append(('request:' + cid[:2], threading.current_thread() is main))
r._on_rebuild = lambda: SEEN.append(('rebuild', threading.current_thread() is main))

def settle(s):
    t0 = time.monotonic()
    while time.monotonic() - t0 < s:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
        time.sleep(0.005)

if sys.argv[1:] == ['fresh']:
    # the relay gone before any worker needs it: the reading thread is the first to touch relay() (it makes the
    # relay there and moves it to the application's thread)
    from electrum.gui.qml import qechannelrestore as crm
    crm._relay = None
r._read_document('content://provider', legacy=True)
settle(0.5)
from electrum.gui.qml import qechannelrestore as crm2
SEEN.append(('relay-on-app-thread', crm2._relay.thread() is app.thread()))
r.do_request_close.__wrapped__(r)
settle(0.5)
t = threading.Thread(target=lambda: r._on_core_event(wallet_obj, 'channels_updated'), name='asyncio-like')
t.start(); t.join(5)
settle(0.5)
print('SEEN', sorted(SEEN), flush=True)
print('MADE', MADE, flush=True)
os._exit(0)
'''


class TestRR1DeliveredOnTheAppThread(unittest.TestCase):

    def test_every_hand_back_runs_on_the_app_thread(self):
        self.check([])

    def test_a_relay_first_made_by_a_worker_thread(self):
        self.check(['fresh'])

    def check(self, argv):
        proc = subprocess.run([sys.executable, '-c', _SCRIPT] + argv, capture_output=True, text=True, cwd=ROOT,
                              env=dict(os.environ, QT_QPA_PLATFORM='offscreen'), timeout=120)
        line = next((l for l in proc.stdout.splitlines() if l.startswith('SEEN ')), None)
        self.assertIsNotNone(line, 'rc %s\n%s\n%s' % (proc.returncode, proc.stdout[-2000:], proc.stderr[-4000:]))
        made = next((l for l in proc.stdout.splitlines() if l.startswith('MADE ')), '')
        print(line, made)
        self.assertEqual("MADE ['MainThread', 'channel-restore-read']" if argv else "MADE ['MainThread']", made)
        self.assertEqual("SEEN [('rebuild', True), ('relay-on-app-thread', True), ('request:', True), "
                         "('request:01', True), ('request:02', True), ('text', True)]", line)
