"""BR-760: a page is left, and what Python made for it goes: whenever the garbage collector comes, on whichever thread, and
whatever event of the core is on its way, the process lives, and what the object has to undo is undone once.

The former code connected `lambda: self.on_destroy()` to the `destroyed` of the object itself. When the collector found the
two before Qt had destroyed the object, it either emptied the function, and the end of the object crashed the process
(signal 11), or on_destroy() was never called. And an event of the core was sent by a signal of the object itself, from
the asyncio thread, also while the GUI thread was deleting the object. Now a class says self.undo_when_gone() and has an
on_destroy(), and events go through one relay (electrum/gui/common_qt/util.py).

Every scenario runs in a process of its own: the cell reads its exit code (a crash is -11) and what it printed at its end.
The pages are made by the QML engine, one object of the real class on an empty page; the core is a stand-in, the asyncio
loop with its thread is the real one.

TestTheRace: processes that do many pages against another thread. The collector's race dies on the former code. The event's
race hardly ever does; it dies on a cure that lets the last reference to an object go on the asyncio thread (P3 says so
without a race). QEChannelDetails is left out of the collector's race: PyQt itself changes its table of connected functions
while the collector walks it (BR-779), and that class meets it most.

The cells of TestTheCode are linters: they read product files as text (labelled `linter`).
"""
import ast
import json
import os
import subprocess
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

_DRIVER = r'''
import asyncio, collections, faulthandler, gc, json, os, sys, tempfile, threading, time, traceback, weakref
from types import SimpleNamespace
from unittest import mock
sys.path.insert(0, sys.argv[1])
scenario, args = sys.argv[2], json.loads(sys.argv[3])

from PyQt6 import sip
from PyQt6.QtCore import QObject, QUrl, QEvent, QCoreApplication, QTimer, pyqtSignal, qInstallMessageHandler
from PyQt6.QtGui import QGuiApplication
from PyQt6.QtQml import QQmlComponent, QQmlEngine, qmlRegisterType

qInstallMessageHandler(lambda *a: None)
app = None if scenario in ('classic', 'no-app') else QGuiApplication(['x'])

from electrum import util
from electrum.simple_config import SimpleConfig
from electrum.gui.common_qt import util as common

gc.disable()  # it comes where the scenario says, or in a thread that the scenario starts
said = []  # what the app would log as an error, or give to its crash reporter
sys.unraisablehook = lambda u: said.append('unraisable %r' % u.exc_value)
sys.excepthook = lambda kind, value, tb: said.append('excepthook %r' % value)
util._logger.error = lambda m, *a, **kw: said.append('logged: ' + str(m).strip().splitlines()[-1])
loop, stop_loop, loop_thread = util.create_and_start_event_loop()


def answer(value):
    print('JSON ' + json.dumps(value), flush=True)
    os._exit(0)


def drain():
    """the asyncio thread has done what it was given so far"""
    done = threading.Event()
    loop.call_soon_threadsafe(loop.call_soon, done.set)
    assert done.wait(10)


def turn(n=3):
    """the GUI's event loop goes round, with its deferred deletions"""
    for _ in range(n):
        app.processEvents()
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)


def on_another_thread(func):
    t = threading.Thread(target=func)
    t.start()
    t.join()


def collect(kind):
    if kind == 'thread':
        on_another_thread(gc.collect)
    elif kind is not None:
        gc.collect(kind)


if scenario not in ('classic', 'no-app'):
    from electrum.gui.qml import (qeapp, qeaddresslistmodel, qebip39recovery, qechannellistmodel, qefx, qeinvoicelistmodel,
                                  qelnurlpay, qenetwork, qeofferpay, qeqr, qerequestdetails, qeserverlistmodel,
                                  qetransactionlistmodel, qewallet)
    from electrum.gui.qml.qeconfig import QEConfig
    config = QEConfig(SimpleConfig({'electrum_path': tempfile.mkdtemp()}))
    qeqr.get_qr_reader = lambda: None


def class_of(name):
    modules = (qeapp, qeaddresslistmodel, qebip39recovery, qechannellistmodel, qefx, qeinvoicelistmodel, qelnurlpay,
               qenetwork, qeofferpay, qeqr, qeserverlistmodel, qetransactionlistmodel)
    return next(getattr(m, name) for m in modules if hasattr(m, name))


class Pages:
    """Pages with one object of the class: made by QML, or (a model of a wallet) by Python, as the child of an object that
    QML made"""
    MODELS = ('QEServerListModel', 'QETransactionListModel', 'QEChannelListModel', 'QEInvoiceListModel',
              'QERequestListModel', 'QEAddressCoinListModel')

    def __init__(self, name):
        self.cls = cls = class_of(name)
        self.made, self.undone = [], []
        self.around_init = lambda make: make()
        init, on_destroy, pages = cls.__init__, cls.on_destroy, self

        def counted_init(obj, *a, **kw):
            pages.made.append(weakref.ref(obj))
            pages.around_init(lambda: init(obj, *a, **kw))

        def counted_on_destroy(obj):
            pages.undone.append(threading.current_thread().name)
            on_destroy(obj)
        cls.__init__, cls.on_destroy = counted_init, counted_on_destroy
        self.registered = cls  # (the engine does not hold the class)
        if name in self.MODELS:
            cls.initModel = lambda obj: None
            core = mock.MagicMock()

            class Holder(QObject):
                def __init__(self, parent=None):
                    super().__init__(parent)
                    self.model = cls(core, parent=self)
            self.registered = Holder
        qmlRegisterType(self.registered, 'cell', 1, 0, 'Subject')
        self.engine = QQmlEngine()
        self.component = QQmlComponent(self.engine)
        self.component.setData(b'import QtQuick\nimport cell 1.0\nItem { property QtObject it: Subject {} }',
                               QUrl('file:///page.qml'))

    def open(self):
        self.made.clear()
        self.undone.clear()
        page = self.component.create()
        assert page is not None, self.component.errorString()
        (ref,) = self.made
        return page, ref


def leave(page):
    """the page goes; its object is still to be deleted by the event loop"""
    page.deleteLater()
    app.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)


def every_line(name):
    """A collection of the young falls on the k-th line of the construction, for every k; the page lives a little, and goes;
    a collection comes before its object is deleted. How the pages ended, and how many there were."""
    pages = Pages(name)
    count, at = [0], [0]

    def trace_lines(frame, event, arg):
        if event == 'line':
            count[0] += 1
            if count[0] == at[0]:
                gc.collect(0)
        return trace_lines

    def traced(make):
        count[0] = 0
        sys.settrace(lambda frame, event, arg: trace_lines if '/electrum/' in frame.f_code.co_filename else None)
        try:
            make()
        finally:
            sys.settrace(None)
    pages.around_init = traced
    gc.collect()
    gc.freeze()  # (only the pages are looked at: faster)
    ends = collections.Counter()

    def one(k, own_cycle, before_the_page_goes, before_the_object_does):
        at[0] = k
        n0 = util.callback_mgr.count_all_callbacks()
        page, ref = pages.open()
        lines = count[0]
        if own_cycle:
            ref()._cell_cycle = ref()
        collect(before_the_page_goes)
        app.processEvents()
        lived = ref() is not None and not sip.isdeleted(ref())
        heard = util.callback_mgr.count_all_callbacks() > n0
        leave(page)
        del page
        collect(before_the_object_does)
        turn()
        gone = ref() is None or sip.isdeleted(ref())
        left = util.callback_mgr.count_all_callbacks() - n0
        ends[json.dumps([lived, heard, gone, len(pages.undone), left])] += 1
        gc.collect()
        return lines
    lines = one(0, False, None, None)
    for k in range(lines + 1):
        for own_cycle in (False, True):
            for before_the_page_goes in (None, 2):
                for before_the_object_does in (None, 2, 'thread'):
                    one(k, own_cycle, before_the_page_goes, before_the_object_does)
    return dict(ends=sorted(json.loads(x) for x in ends), every_line=sum(ends.values()) == 1 + 12 * (lines + 1), said=said)


def what_is_undone(what, before_the_object_does):
    """what an object holds outside itself, after its page has gone (and a collection before the object goes)"""
    name = dict(hold='QERequestDetails', timer='QERequestDetails', transport='QESwapHelper', scan='QEBip39RecoveryListModel',
                pool='QEQRParser', lnurl='QELnurlPay', offer='QEOfferPay', wallet_signal='QEChannelDetails')[what]
    pages = Pages(name)
    page, ref = pages.open()
    obj = ref()

    async def forever(*a, **kw):
        await asyncio.sleep(1000)
    if what == 'hold':
        released = []
        hold = SimpleNamespace(release=lambda key: loop.call_soon_threadsafe(released.append, key))
        qerequestdetails.PaymentHold = SimpleNamespace(instance=lambda: hold)
        obj._holding_key = 'the key'
        read = lambda: released
    elif what == 'timer':
        fired = []
        timer = obj._timer
        timer.timeout.connect(lambda: fired.append(1))
        timer.start(50)
        read = lambda: [sip.isdeleted(timer), time.sleep(0.1), turn(), fired]
    elif what == 'transport':
        fut = obj.transport_task = asyncio.run_coroutine_threadsafe(forever(), loop)
        fut.add_done_callback(lambda f: setattr(obj_ref(), 'transport_task', None) if obj_ref() else None)
        obj_ref = ref
        read = lambda: fut.cancelled()
    elif what == 'scan':
        with mock.patch.object(qebip39recovery, 'account_discovery', forever), \
                mock.patch.object(qebip39recovery.Network, 'get_instance', lambda: None):
            obj.startScan('standard', 'abandon ' * 11 + 'about', '')
        fut = obj._scan_fut
        read = lambda: fut.cancelled()
    elif what == 'pool':
        pool = obj._decoder
        pool.submit(int).result(10)
        worker = next(t for t in threading.enumerate() if t.name.startswith('QEQRParser'))

        def read():
            worker.join(10)
            return worker.is_alive()
    elif what in ('lnurl', 'offer'):
        links = []  # of two presses of «Pay», the page's own code; the payment is a stand-in

        def session(*a, hooks, **kw):
            links.append(hooks)
            return SimpleNamespace(hooks=hooks, try_start=lambda: True, run=lambda: asyncio.sleep(0), hashes=[])
        qelnurlpay.PaymentHold = SimpleNamespace(instance=lambda: None)
        qelnurlpay.LnurlPayment = qeofferpay.offer_pay.OfferPayment = session
        obj._wallet = SimpleNamespace(wallet=None)
        obj._can_press = lambda: True
        obj._total_msat = lambda: 1000
        obj._refresh = lambda: None
        press = getattr(obj, 'make_session', None) or (lambda: pages.cls._pay_authed.__wrapped__(obj))
        for _ in range(2):
            obj._state = obj.AUTH
            obj._set_state = lambda state: None
            press()
        del press, obj._can_press, obj._total_msat, obj._set_state
        before = [link.gone for link in links]
        read = lambda: [before, [link.gone for link in links]]
    elif what == 'wallet_signal':
        class Wallet(QObject):
            balanceChanged = pyqtSignal()
        wallet = Wallet()
        obj._follow_wallet(wallet)
        n = wallet.receivers(wallet.balanceChanged)
        read = lambda: [n, wallet.receivers(wallet.balanceChanged), wallet.balanceChanged.emit()]
    del obj
    leave(page)
    del page
    collect(before_the_object_does)
    turn()
    drain()
    return dict(it=read(), undone=len(pages.undone), said=said)


class Core:
    """the stand-in of the core for the pages that hear an event: the event is about the wallet and the thing they show"""
    channel_id = bytes(32)
    # event -> the class of the page's object, and its signal that says the event was heard
    HEARD_BY = dict(channel=('QEChannelDetails', 'channelChanged'),
                    adb_set_up_to_date=('QEChannelDetails', 'fromStateChanged'),
                    wallet_updated=('QEChannelDetails', 'fromStateChanged'),
                    saved_state=('QEChannelDetails', 'fromStateChanged'),
                    request_status=('QERequestDetails', 'statusChanged'),
                    label_changed=('QEAddressDetails', 'labelChanged'),
                    verified=('QETxCanceller', 'txMined'),
                    removed_transaction=('QETxCanceller', 'txRemoved'))

    def __init__(self, event):
        self.name, self.signal = self.HEARD_BY[event]
        self.adb = self
        self.event = (event, *dict(channel=(self, self), adb_set_up_to_date=(self,), wallet_updated=(self,),
                                   saved_state=(self, self.channel_id, 'x'), request_status=(self, 'k', 3),
                                   label_changed=(self, 'a', 'x'), verified=(self, 't', None),
                                   removed_transaction=(self, SimpleNamespace(txid=lambda: 't')))[event])

    def shown_by(self, obj):
        obj._wallet = SimpleNamespace(wallet=self)
        if self.name == 'QEChannelDetails':
            obj._channelid = self.channel_id.hex()
        elif self.name == 'QERequestDetails':
            obj._key = 'k'
            obj._holding_key = 'k'
            obj._update_hold = lambda: None
        elif self.name == 'QEAddressDetails':
            obj._address = 'a'
        elif self.name == 'QETxCanceller':
            obj._txid = 't'


def on_its_way(event, loop_goes_on):
    """An event of the core is taken by the asyncio thread; it is held there; the page goes; the thread goes on before or
    after the object is deleted"""
    released = []
    hold = SimpleNamespace(release=lambda key: loop.call_soon_threadsafe(released.append, key))
    qerequestdetails.PaymentHold = SimpleNamespace(instance=lambda: hold)
    core, reached = Core(event), []
    pages = Pages(core.name)
    page, ref = pages.open()
    core.shown_by(ref())
    n0 = util.callback_mgr.count_all_callbacks()
    if loop_goes_on == 'the page is there':
        getattr(ref(), core.signal).connect(lambda: reached.append(threading.current_thread().name))
    go_on = threading.Event()
    loop.call_soon_threadsafe(go_on.wait)
    util.trigger_callback(*core.event)
    if loop_goes_on == 'the page is there':
        go_on.set()
        drain()
        turn()
        return dict(reached=reached, said=said)
    leave(page)
    del page
    if loop_goes_on == 'before':
        go_on.set()
        drain()
    turn()
    left = util.callback_mgr.count_all_callbacks()  # (the collector is off: nothing waits for it)
    if loop_goes_on == 'after':
        go_on.set()
        drain()
    turn()
    drain()
    return dict(undone=pages.undone, left=left, released=released, said=said)


def python_made(who):
    """objects that never had a page"""
    core = mock.MagicMock()
    n0 = util.callback_mgr.count_all_callbacks()
    count = lambda: util.callback_mgr.count_all_callbacks() - n0
    if who == 'held, then let go':
        obj = class_of('QEAddressDetails')()
        ref = weakref.ref(obj)
        gc.collect(); turn(); gc.collect()
        held = [not sip.isdeleted(obj), count()]
        del obj
        gc.collect(); turn()
        return dict(it=[held, ref() is None, count()], said=said)
    if who == 'child':
        parent = QObject()
        model = class_of('QEChannelListModel')
        model.initModel = lambda obj: None
        obj = model(core, parent=parent)
        gc.collect(); turn()
        held = [not sip.isdeleted(obj), count()]
        sip.delete(parent)
        return dict(it=[held, sip.isdeleted(obj), count()], said=said)
    if who == 'wallet':
        core.is_up_to_date.return_value = True
        core.lnworker = None
        obj = qewallet.QEWallet.getOrCreateInstanceFor(core)
        find = lambda: qewallet.QEWallet.getInstanceFor(core)
    elif who == 'network':
        core.get_local_height.return_value = core.get_server_height.return_value = 1
        core.get_blockchains.return_value = {}
        qenetwork.QENetwork._recompute_gossip_map = lambda obj: None
        obj = qenetwork.QENetwork(core)
        find = lambda: obj
    elif who == 'fx':
        obj = qefx.QEFX(core, config.config, is_android=False)
        find = lambda: obj
    gc.collect(); turn(); gc.collect()
    held = [find() is obj, not sip.isdeleted(obj), count() > 0]
    obj.deleteLater()  # (QEDaemon ends a wallet like this)
    turn()
    return dict(it=[held, sip.isdeleted(obj), count(), None if who != 'wallet' else find()], said=said)


def the_app_ends(how):
    """with a page still open; the end of the process is the answer"""
    pages = [Pages('QERequestDetails')]
    page, ref = pages[0].open()
    own = class_of('QEAddressDetails')()
    print('JSON ' + json.dumps('open'), flush=True)
    if how == 'engine':
        page.setParent(pages[0].engine)
        sip.delete(pages[0].engine)
    elif how == 'app':
        sip.delete(app)
    gc.enable()
    loop.call_soon_threadsafe(stop_loop.set_result, 1)
    loop_thread.join(10)


def make_listener(base):
    """one class for the base (its name has no dot before the method's: event_listener() asks for that)"""
    space = dict(base=base, common=common, threading=threading, __name__='cell')
    exec(LISTENER, space)
    return space['Listener']


LISTENER = """
class Listener(base, common.QtEventListener):
    log = []

    def __init__(self, name):
        super().__init__()
        self.name = name
        self.thread = 'a field: ElectrumWindow keeps its worker under this name'
        self.register_callbacks()

    @common.qt_event_listener
    def on_event_a(self, x):
        self.log.append([self.name, 'a', x, threading.current_thread().name])

    @common.qt_event_listener
    def on_event_b(self, x):
        self.log.append([self.name, 'b', x, threading.current_thread().name])

    @common.qt_event_listener
    def on_event_bad(self):
        raise ValueError('bad')
"""


def classic():
    """a widget of the classic interface: it never says undo_when_gone()"""
    global app
    from PyQt6.QtWidgets import QApplication, QWidget
    app = QApplication(['x'])
    Listener = make_listener(QWidget)
    log, out = Listener.log, {}

    def note(what):
        out[what] = [list(log), list(said)]
        log.clear()
        said.clear()

    def send(*event):
        util.trigger_callback(*event)
        drain()
    w = Listener('w')
    w.on_event_a(1)
    log.append('returned')
    note('called on the GUI thread')
    for i in range(2):
        send('a', i)
        send('b', i)
    log.append('the event loop goes on')
    turn()
    note('events')
    send('bad')
    turn()
    note('a handler fails')
    send('a', 'x')
    w.unregister_callbacks()
    turn()
    note('on its way, unregistered')
    send('a', 'x')
    w.on_event_a('x')
    turn()
    note('not registered')
    w.register_callbacks()
    send('a', 'again')
    turn()
    note('registered again')
    send('a', 'x')
    w.unregister_callbacks()
    w.register_callbacks()
    turn()
    note('on its way, hidden and shown')
    send('a', 'x')
    sip.delete(w)
    turn()
    note('on its way, deleted')
    send('a', 'x')
    w.on_event_a('x')
    turn()
    note('deleted, never unregistered')
    n = util.callback_mgr.count_all_callbacks()
    sys.last_exc = sys.last_value = sys.last_traceback = None  # (the frames of the handler that failed)
    del w
    gc.collect()
    out['callbacks'] = [n, util.callback_mgr.count_all_callbacks()]
    return out


def no_app():
    """a listener outlives its application, and the next application has its own"""
    Listener, out = make_listener(QObject), []
    listeners = []
    for i in range(2):
        application = QCoreApplication(['x'])
        listeners.append(Listener('of app %d' % i))
        util.trigger_callback('a', i)
        drain()
        application.processEvents()
        out.append(sorted(Listener.log))
        Listener.log.clear()
        sip.delete(application)
        util.trigger_callback('a', 'x')
        drain()
        out.append(list(said))
        for listener in listeners:
            listener.unregister_callbacks()
    return out


def race(event, who, n):
    """n pages, and on the other thread either an event sent right before each page goes, or the collector all the time"""
    sys.setswitchinterval(0.005)
    core = Core(event)
    pages = Pages(core.name)
    hold = SimpleNamespace(release=lambda key: loop.call_soon_threadsafe(lambda: None))
    qerequestdetails.PaymentHold = SimpleNamespace(instance=lambda: hold)
    undone = 0
    if who == 'collector':
        gc.collect()
        gc.freeze()

        def forever():
            while True:
                gc.collect()
                time.sleep(0)
        threading.Thread(target=forever, daemon=True, name='Collector').start()
    else:
        gc.enable()
    for _ in range(n):
        page, ref = pages.open()
        core.shown_by(ref())
        app.processEvents()
        if who == 'event':
            util.trigger_callback(*core.event)
        leave(page)
        del page
        for _ in range(2):  # (nothing between the page's end and its object's: the threads meet there)
            app.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
        undone += len(pages.undone)
    return dict(undone=undone, said=said)


if scenario == 'ends':
    the_app_ends(*args)
else:
    try:
        answer({'every-line': every_line, 'undone': what_is_undone, 'on-its-way': on_its_way, 'python-made': python_made,
                'classic': classic, 'no-app': no_app, 'race': race}[scenario](*args))
    except BaseException:
        traceback.print_exc()
        os._exit(3)  # (the asyncio thread would keep the process)
'''


def run(scenario, *args, timeout=240):
    """the scenario in a process of its own: (exit code, its answer or None, the end of its stderr)"""
    env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
    proc = subprocess.run([sys.executable, '-X', 'faulthandler', '-c', _DRIVER, ROOT, scenario, json.dumps(args)],
                          capture_output=True, text=True, env=env, timeout=timeout)
    answers = [json.loads(x[5:]) for x in proc.stdout.splitlines() if x.startswith('JSON ')]
    return proc.returncode, answers[0] if answers else None, proc.stderr[-3000:]


class _Case(unittest.TestCase):
    maxDiff = None

    def each(self, expected: dict, scenario: str, *, workers: int = 4):
        """a process for every key of `expected` (its arguments); each lives and answers the value"""
        with ThreadPoolExecutor(workers) as pool:
            results = list(pool.map(lambda key: run(scenario, *key), expected))
        for (key, value), (rc, answer, err) in zip(expected.items(), results):
            with self.subTest(scenario=scenario, args=key):
                self.assertEqual(0, rc, 'the process died: ' + err)
                self.assertEqual(value, answer)


# the classes of the pages and of the models: does it hear events of the core
CLASSES = {
    'QEAddressDetails': True, 'QETxDetails': True, 'QEChannelDetails': True, 'QEInvoice': True, 'QEInvoiceParser': True,
    'QESwapHelper': True, 'QERequestDetails': True, 'QETxRbfFeeBumper': True, 'QETxCpfpFeeBumper': True,
    'QETxCanceller': True, 'QEQRParser': False, 'QEBip39RecoveryListModel': False, 'QELnurlPay': False,
    'QEOfferPay': False, 'QEServerListModel': True, 'QETransactionListModel': True, 'QEChannelListModel': True,
    'QEInvoiceListModel': True, 'QERequestListModel': True, 'QEAddressCoinListModel': True,
}


class TestThePageGoes(_Case):

    def test_p1_a_collection_at_every_line_of_the_construction(self):
        # one end for all pages: it lived, it heard events, it is gone, undone once, no callback left
        self.each({(name,): dict(ends=[[True, hears, True, 1, 0]], every_line=True, said=[])
                   for name, hears in CLASSES.items()}, 'every-line')

    def test_p2_what_is_undone(self):
        after = {'hold': ['the key'], 'timer': [True, None, None, []], 'transport': True, 'scan': True, 'pool': False,
                 'lnurl': [[False, False], [True, True]], 'offer': [[False, False], [True, True]],
                 'wallet_signal': [2, 0, None]}
        self.each({(what, collection): dict(it=it, undone=1, said=[])
                   for what, it in after.items() for collection in (None, 2, 'thread')}, 'undone')

    def test_p3_an_event_on_its_way_reaches_no_dead_object(self):
        # every event that QEChannelDetails and TxMonMixin hear, and one of two more classes
        events = ('channel', 'adb_set_up_to_date', 'wallet_updated', 'saved_state', 'verified', 'removed_transaction',
                  'request_status', 'label_changed')
        expected = {}
        for name in events:
            released = ['k'] if name == 'request_status' else []
            for loop_goes_on in ('before', 'after'):
                expected[(name, loop_goes_on)] = dict(undone=['MainThread'], left=0, released=released, said=[])
            # the same event, the page still there: it is heard, on the GUI thread
            expected[(name, 'the page is there')] = dict(reached=['MainThread'], said=[])
        self.each(expected, 'on-its-way')

    def test_p3a_an_object_has_no_signal_of_the_mixins_to_emit(self):
        from PyQt6.QtCore import QObject
        from electrum.gui.common_qt.util import QtEventListener

        class Listener(QObject, QtEventListener):
            pass
        meta = Listener.staticMetaObject
        self.assertEqual([], [bytes(meta.method(i).name()).decode() for i in range(meta.methodOffset(), meta.methodCount())])


class TestNoPage(_Case):

    def test_p4_objects_made_by_python(self):
        self.each({('held, then let go',): dict(it=[[True, 1], True, 0], said=[]),
                   ('child',): dict(it=[[True, 4], True, 0], said=[]),
                   ('wallet',): dict(it=[[True, True, True], True, 0, None], said=[]),
                   ('network',): dict(it=[[True, True, True], True, 0, None], said=[]),
                   ('fx',): dict(it=[[True, True, True], True, 0, None], said=[])}, 'python-made')

    def test_p5_the_app_ends_with_a_page_open(self):
        self.each({(how,): 'open' for how in ('engine', 'app', 'exit')}, 'ends')

    def test_p5a_a_listener_outlives_its_application(self):
        # events that come after the application has gone are dropped without a word, and the next application's arrive
        self.each({(): [[['of app 0', 'a', 0, 'MainThread']], [], [['of app 1', 'a', 1, 'MainThread']], []]}, 'no-app')

    def test_p6_a_widget_of_the_classic_interface(self):
        gui = 'MainThread'
        self.each({(): {
            'called on the GUI thread': [[['w', 'a', 1, gui], 'returned'], []],
            'events': [['the event loop goes on', ['w', 'a', 0, gui], ['w', 'b', 0, gui], ['w', 'a', 1, gui],
                        ['w', 'b', 1, gui]], []],
            'a handler fails': [[], ["excepthook ValueError('bad')"]],
            'on its way, unregistered': [[], []],
            'not registered': [[], []],
            'registered again': [[['w', 'a', 'again', gui]], []],
            'on its way, hidden and shown': [[], []],
            'on its way, deleted': [[], []],
            'deleted, never unregistered': [[], []],
            'callbacks': [3, 0],
        }}, 'classic')


class TestTheRace(_Case):
    """many pages against the other thread; a crash is the red (rc -11), a deadlock the timeout"""

    def test_p8_an_event_right_before_every_page_goes(self):
        n = 15_000
        self.each({(name, 'event', n): dict(undone=n, said=[]) for name in ('request_status', 'label_changed')}, 'race')

    def test_p9_the_collector_on_another_thread_all_the_time(self):
        n = 5_000
        self.each({(name, 'collector', n): dict(undone=n, said=[]) for name in ('request_status', 'label_changed')},
                  'race')


def _product_files():
    for folder in ('electrum/gui/qml', 'electrum/gui/common_qt'):
        for path, dirs, files in os.walk(os.path.join(ROOT, folder)):
            for f in sorted(files):
                if f.endswith('.py'):
                    yield os.path.join(path, f)


def uses_of_destroyed(tree) -> list:
    """every `<x>.destroyed` but `<x>.destroyed.connect(<a.b>)`, x not `self`, and `<x>.destroyed.disconnect(<a.b>)`"""
    fine, whole = set(), {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in ('connect', 'disconnect'):
            signal = node.func.value
            whole[id(signal)] = node  # (what the linter shows)
            if len(node.args) == 1 and isinstance(node.args[0], ast.Attribute) and not node.keywords \
                    and (node.func.attr == 'disconnect' or ast.unparse(signal) != 'self.destroyed'):
                fine.add(id(signal))
    return [ast.unparse(whole.get(id(node), node)) for node in ast.walk(tree)
            if isinstance(node, ast.Attribute) and node.attr == 'destroyed' and id(node) not in fine]


def _calls_self(node, name) -> bool:
    return any(isinstance(n, ast.Call) and ast.unparse(n.func) == f'self.{name}' for n in ast.walk(node))


def listeners_never_undone(tree) -> list:
    """classes that register for the events of the core and never ask to be undone, or have nothing to call then"""
    out = []
    for cls in ast.walk(tree):
        if isinstance(cls, ast.ClassDef) and _calls_self(cls, 'register_callbacks'):
            methods = {f.name for f in cls.body if isinstance(f, ast.FunctionDef)}
            if not _calls_self(cls, 'undo_when_gone') or 'on_destroy' not in methods:
                out.append(cls.name)
    return out


def handlers_on_the_asyncio_thread(tree) -> list:
    """classes that ask to be undone, with a handler under a bare @event_listener: it runs on the asyncio thread, and a signal
    of the object that it emits there may meet the end of the object"""
    return [cls.name for cls in ast.walk(tree)
            if isinstance(cls, ast.ClassDef) and _calls_self(cls, 'undo_when_gone')
            and any(ast.unparse(d).split('.')[-1] == 'event_listener'
                    for f in cls.body if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef)) for d in f.decorator_list)]


def locks_of_on_destroy(tree) -> list:
    """classes whose on_destroy() has a `with`"""
    return [cls.name for cls in ast.walk(tree) if isinstance(cls, ast.ClassDef)
            for f in cls.body if isinstance(f, ast.FunctionDef) and f.name == 'on_destroy'
            if any(isinstance(n, (ast.With, ast.AsyncWith)) for n in ast.walk(f))]


def calls_of_on_destroy(tree) -> dict:
    """class -> what its on_destroy() calls"""
    return {cls.name: sorted({ast.unparse(n.func) for n in ast.walk(f) if isinstance(n, ast.Call)})
            for cls in ast.walk(tree) if isinstance(cls, ast.ClassDef)
            for f in cls.body if isinstance(f, ast.FunctionDef) and f.name == 'on_destroy'}


class TestTheCode(unittest.TestCase):
    """linter: these read product files as text; no behaviour is measured here"""

    def trees(self):
        for path in _product_files():
            with open(path, encoding='utf-8') as f:
                yield os.path.relpath(path, ROOT), ast.parse(f.read())

    def test_p7_no_function_on_destroyed_and_every_listener_is_undone(self):
        """linter"""
        found = {path: x for path, tree in self.trees()
                 if (x := uses_of_destroyed(tree) + listeners_never_undone(tree))}
        # the one exception: a list of signals and their methods, to disconnect them (_on_full_log_consent_closed)
        self.assertEqual({'electrum/gui/qml/qeapp.py': ['dialog.destroyed']}, found,
                         'to undo something as an object goes, say self.undo_when_gone() and write on_destroy() '
                         '(common_qt/util.py, UndoneWhenGone); to the `destroyed` of another object connect a method only, '
                         'written there: x.destroyed.connect(a.method)')

    def test_p7b_events_go_through_the_relay(self):
        """linter: the three that live as long as the app or a wallet are left (BR-779)"""
        found = {name for _path, tree in self.trees() for name in handlers_on_the_asyncio_thread(tree)}
        self.assertEqual({'QEWallet', 'QENetwork', 'QEFX'}, found, 'a handler of a page\'s object is a @qt_event_listener')

    def test_p7a_the_linter_sees_what_it_is_for(self):
        bad = ast.parse("""
class A:
    def __init__(self):
        self.register_callbacks()
        self.destroyed.connect(self.x)
        w.destroyed.connect(lambda: 1)
        w.destroyed.connect(partial(f, 1))
        w.destroyed.connect(slot=run.gone)
        signal = self.destroyed
        for s in (w.closed, w.destroyed):
            s.connect(lambda: 1)
        w.destroyed.connect(run.gone)
        w.destroyed.disconnect(run.gone)

class B:
    def __init__(self):
        self.undo_when_gone()

    @util.event_listener
    def on_event_a(self):
        pass

    @qt_event_listener
    def on_event_b(self):
        pass

    def on_destroy(self):
        with self.lock:
            pass

class C:
    def __init__(self):
        self.undo_when_gone()

    @qt_event_listener
    def on_event_a(self):
        pass

    def on_destroy(self):
        self.x()
""")
        self.assertEqual(['self.destroyed', 'self.destroyed.connect(self.x)', 'w.destroyed',
                          'w.destroyed.connect(lambda: 1)', 'w.destroyed.connect(partial(f, 1))',
                          'w.destroyed.connect(slot=run.gone)'], sorted(uses_of_destroyed(bad)))
        self.assertEqual(['A'], listeners_never_undone(bad))
        self.assertEqual(['B'], handlers_on_the_asyncio_thread(bad))
        self.assertEqual(['B'], locks_of_on_destroy(bad))
        self.assertEqual({'B': [], 'C': ['self.x']}, calls_of_on_destroy(bad))

    def test_p10_on_destroy_calls_nothing_of_qt(self):
        """linter: on_destroy() may run on any thread while Qt deletes the object: these calls take no lock but the re-entrant
        one of the callbacks, and make no call of Qt that is not guarded. QEWallet is the one exception: its table of
        instances holds it until its own on_destroy(), so that always runs on the GUI thread, as Qt destroys the wallet's
        object."""
        what_to_do = ('on_destroy() may run on any thread, at any point of the code there: no lock, no unguarded call of Qt '
                      '(common_qt/util.py, UndoneWhenGone). When what it calls keeps to that, add the call to `allowed`, '
                      'and a new class to the list below and to CLASSES (P1)')
        self.assertEqual([], [name for _path, tree in self.trees() for name in locks_of_on_destroy(tree)], what_to_do)
        allowed = {'self.unregister_callbacks', 'self._release_hold', 'self.cancelScan', 'transport_task.cancel',
                   'self._decoder.shutdown'}
        calls = {name: x for _path, tree in self.trees() for name, x in calls_of_on_destroy(tree).items()}
        self.assertIn('self._channelGate.stop', calls.pop('QEWallet'))
        self.assertEqual(['NotImplementedError'], calls.pop('UndoneWhenGone'))
        self.assertEqual({}, {name: x for name, x in calls.items() if not set(x) <= allowed}, what_to_do)
        self.assertEqual({'QEAddressCoinListModel', 'QEAddressDetails', 'QEBip39RecoveryListModel', 'QEChannelDetails',
                          'QEChannelListModel', 'QEFX', 'QEInvoice', 'QEInvoiceListModel', 'QELnurlPay', 'QENetwork',
                          'QEOfferPay', 'QEQRParser', 'QERequestDetails', 'QERequestListModel', 'QEServerListModel',
                          'QESwapHelper', 'QETransactionListModel', 'QETxDetails', 'TxMonMixin'}, set(calls), what_to_do)
