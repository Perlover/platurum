"""Reviewer B probe C (lens 2, «page closed mid-request» / «mid-read»): the REAL QEChannelBackupRestore, created by QML
as the restore page creates it (`ChannelBackupRestore {}` inside the page), its REAL request thread
(do_request_close) or reading thread (_read_document) held in the middle by a stub network / document provider; the
QML item that owns it is destroyed (the page popped: back, «Later»), then the thread goes on. The process must
survive (print SURVIVED, exit 0). Nothing of the product is replaced except where the facts come from (the core, the
provider, the network)."""
import os
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

_SCRIPT = r'''
import os, sys, threading, time, types
sys.path.insert(0, os.getcwd())
mode = sys.argv[1]
from PyQt6.QtCore import QObject, QUrl, QEventLoop, QCoreApplication, QEvent
from PyQt6.QtGui import QGuiApplication
from PyQt6.QtQml import QQmlComponent, QQmlEngine, qmlRegisterType
from electrum.gui.qml.qechannelrestore import QEChannelBackupRestore

gate = threading.Event()
C1 = b'\x01' * 32

class Network:
    def run_from_another_thread(self, coro):
        coro.close()
        gate.wait(20)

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
        gate.wait(20)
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
c.setData(b'import QtQuick\nimport org.electrum 1.0\nItem { ChannelBackupRestore { objectName: "r" } }', QUrl.fromLocalFile('/tmp/rvb-page.qml'))
page = c.create()
assert page is not None, c.errorString()
r = OBJ[-1]
lw = LW()
r._wallet = types.SimpleNamespace(wallet=types.SimpleNamespace(lnworker=lw, storage=None),
                                  channelBackup=types.SimpleNamespace(documents=Docs()))
r.requestable = lambda: [C1]
r._node_of = lambda cid: cid

def settle(s):
    t0 = time.monotonic()
    while time.monotonic() - t0 < s:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
        time.sleep(0.005)

if mode == 'request':
    r.do_request_close.__wrapped__(r)     # the body after the person confirmed and auth passed
elif mode == 'read':
    r._read_document('content://slow-provider', legacy=True)
settle(0.3)
print('IN FLIGHT', r.busy, flush=True)
del r
page.deleteLater()                        # the page popped (QML destroys it and the object it owns)
settle(0.5)
print('PAGE GONE', flush=True)
gate.set()
settle(1.5)
print('SURVIVED', flush=True)
os._exit(0)
'''


def run(mode):
    proc = subprocess.run([sys.executable, '-c', _SCRIPT, mode], capture_output=True, text=True, cwd=ROOT,
                          env=dict(os.environ, QT_QPA_PLATFORM='offscreen'), timeout=120)
    return proc.returncode, [l for l in proc.stdout.splitlines() if l and l[0].isupper()]


class TestReviewBClosedMidFlight(unittest.TestCase):

    def test_closed_mid_request(self):
        rc, lines = run('request')
        print('C request', rc, lines)
        self.assertEqual((0, ['IN FLIGHT True', 'PAGE GONE', 'SURVIVED']), (rc, lines))

    def test_closed_mid_read(self):
        rc, lines = run('read')
        print('C read', rc, lines)
        self.assertEqual((0, ['IN FLIGHT True', 'PAGE GONE', 'SURVIVED']), (rc, lines))
