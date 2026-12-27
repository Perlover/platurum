import queue
import sys
import weakref
from contextlib import contextmanager
from functools import wraps
from typing import Optional, NamedTuple, Callable, Iterator
import os.path

from PyQt6 import QtGui, sip
from PyQt6.QtCore import Qt, QThread, QObject, pyqtSignal, pyqtSlot
from PyQt6.QtGui import QColor, QPen, QPaintDevice, QFontDatabase, QImage
import qrcode

from electrum.i18n import _
from electrum.logging import Logger, get_logger
from electrum.util import EventListener, event_listener

_logger = get_logger(__name__)

_cached_font_ids: dict[str, int] = {}


@contextmanager
def ignore_if_destroyed(qobj: QObject) -> Iterator[None]:
    """
    Objects owned by qt (e.g. a child of a dialog) or by QML are destroyed as soon as the user
    closes the dialog, while threads and tasks may still hold a reference to the python wrapper,
    and writing a property or emitting a signal on it then raises RuntimeError.
    Any other RuntimeError is re-raised.
    """
    try:
        yield
    except RuntimeError:
        if not sip.isdeleted(qobj):
            raise
        _logger.debug(f'{type(qobj).__name__} has been destroyed, ignoring')


def get_font_id(filename: str) -> int:
    font_id = _cached_font_ids.get(filename)
    if font_id is not None:
        return font_id
    # font_id will be negative on error
    font_id = QFontDatabase.addApplicationFont(
        os.path.join(os.path.dirname(__file__), '..', 'fonts', filename)
    )
    _cached_font_ids[filename] = font_id
    return font_id


def draw_qr(
    *,
    qr: Optional[qrcode.main.QRCode],
    paint_device: QPaintDevice,  # target to paint on
    is_enabled: bool = True,
    min_boxsize: int = 2,  # min size in pixels of single black/white unit box of the qr code
) -> None:
    """Draw 'qr' onto 'paint_device'.
    - qr.box_size is ignored. We will calculate our own boxsize to fill the whole size of paint_device.
    - qr.border is respected.
    """
    black = QColor(0, 0, 0, 255)
    grey = QColor(196, 196, 196, 255)
    white = QColor(255, 255, 255, 255)
    black_pen = QPen(black) if is_enabled else QPen(grey)
    black_pen.setJoinStyle(Qt.PenJoinStyle.MiterJoin)

    if not qr:
        qp = QtGui.QPainter()
        qp.begin(paint_device)
        qp.setBrush(white)
        qp.setPen(white)
        r = qp.viewport()
        qp.drawRect(0, 0, r.width(), r.height())
        qp.end()
        return

    # note: next line can raise qrcode.exceptions.DataOverflowError (or ValueError)
    matrix = qr.get_matrix()  # includes qr.border
    k = len(matrix)
    qp = QtGui.QPainter()
    qp.begin(paint_device)
    r = qp.viewport()
    framesize = min(r.width(), r.height())
    boxsize = int(framesize / k)
    if boxsize < min_boxsize:
        # The amount of data is still within what can fit into a QR code,
        # however we don't have enough pixels to draw it.
        qp.setBrush(white)
        qp.setPen(white)
        qp.drawRect(0, 0, r.width(), r.height())
        qp.setBrush(black)
        qp.setPen(black)
        qp.drawText(0, 20, _("Cannot draw QR code") + ":")
        qp.drawText(0, 40, _("Not enough space available."))
        qp.end()
        return
    size = k * boxsize
    left = (framesize - size) / 2
    top = (framesize - size) / 2
    # Draw white background with margin
    qp.setBrush(white)
    qp.setPen(white)
    qp.drawRect(0, 0, framesize, framesize)
    # Draw qr code
    qp.setBrush(black if is_enabled else grey)
    qp.setPen(black_pen)
    for r in range(k):
        for c in range(k):
            if matrix[r][c]:
                qp.drawRect(
                    int(left + c * boxsize), int(top + r * boxsize),
                    boxsize - 1, boxsize - 1)
    qp.end()


def paintQR(data) -> Optional[QImage]:
    if not data:
        return None

    # Create QR code
    qr = qrcode.QRCode()
    qr.add_data(data)

    # Create a QImage to draw on
    matrix = qr.get_matrix()
    k = len(matrix)
    boxsize = 5
    size = k * boxsize

    # Create the image with appropriate size
    base_img = QImage(size, size, QImage.Format.Format_ARGB32)

    # Use draw_qr to paint on the image
    draw_qr(
        qr=qr,
        paint_device=base_img,
        is_enabled=True,
        min_boxsize=boxsize
    )

    return base_img


class TaskThread(QThread, Logger):
    """Thread that runs background tasks.  Callbacks are guaranteed
    to happen in the context of its parent."""

    class Task(NamedTuple):
        task: Callable
        cb_success: Optional[Callable]
        cb_done: Optional[Callable]
        cb_error: Optional[Callable]
        cancel: Optional[Callable] = None

    doneSig = pyqtSignal(object, object, object)

    def __init__(self, parent, on_error=None):
        QThread.__init__(self, parent)
        Logger.__init__(self)
        self.on_error = on_error
        self.tasks = queue.Queue()
        self._cur_task = None  # type: Optional[TaskThread.Task]
        self._stopping = False
        self.doneSig.connect(self.on_done)
        self.start()

    def add(self, task, on_success=None, on_done=None, on_error=None, *, cancel=None):
        if self._stopping:
            self.logger.warning(f"stopping or already stopped but tried to add new task.")
            return
        on_error = on_error or self.on_error
        task_ = TaskThread.Task(task, on_success, on_done, on_error, cancel=cancel)
        self.tasks.put(task_)

    def run(self):
        while True:
            if self._stopping:
                break
            task = self.tasks.get()  # type: TaskThread.Task
            self._cur_task = task
            if not task or self._stopping:
                break
            try:
                result = task.task()
                self.doneSig.emit(result, task.cb_done, task.cb_success)
            except BaseException:
                self.doneSig.emit(sys.exc_info(), task.cb_done, task.cb_error)

    def on_done(self, result, cb_done, cb_result):
        # This runs in the parent's thread.
        if cb_done:
            cb_done()
        if cb_result:
            cb_result(result)

    def stop(self):
        self._stopping = True
        # try to cancel currently running task now.
        # if the task does not implement "cancel", we will have to wait until it finishes.
        task = self._cur_task
        if task and task.cancel:
            task.cancel()
        # cancel the remaining tasks in the queue
        while True:
            try:
                task = self.tasks.get_nowait()
            except queue.Empty:
                break
            if task and task.cancel:
                task.cancel()
        self.tasks.put(None)  # in case the thread is still waiting on the queue
        self.exit()
        self.wait()


class _Undoing:
    """The record of one object that has something to undo when it goes (UndoneWhenGone). The two hold each other until
    Qt destroys the object.

    Platurum (BR-760): a method of this record is what `destroyed` calls, never a function. PyQt holds a function strongly,
    and shows it to the garbage collector as held by the Python side of the object: when the two were garbage together, the
    collector emptied the function while Qt still had the object, and the end of the object called it (signal 11). A
    method of a plain object PyQt holds weakly: it is called whole, or not at all.
    """

    def __init__(self, qobj: QObject):
        self._held = [qobj]
        qobj.destroyed.connect(self.on_destroyed)

    def claim(self) -> Optional[QObject]:
        """the object, for the one who undoes it; None if that has been done. One step: the collector may come on another
        thread while Qt destroys the object"""
        try:
            return self._held.pop()
        except IndexError:
            return None

    def on_destroyed(self) -> None:
        qobj = self.claim()
        if qobj is not None:
            qobj.on_destroy()


class UndoneWhenGone:
    """Use as a mixin for a QObject that has something to undo when it goes: on_destroy() is called once, as Qt destroys
    the object (its page was left), or as the garbage collector finds it before that, whichever comes first.
    - undo_when_gone() is called once, in __init__, after the fields that on_destroy() reads.
    - never connect a function to the `destroyed` of the object itself instead: see _Undoing.
    - on_destroy() usually runs on the GUI thread, the Qt side of the object gone; but the collector may call it on any
      thread, at any point of the code there, while Qt is deleting the object. So it takes no lock but the re-entrant one
      of unregister_callbacks(), and makes no call of Qt that is not guarded (ignore_if_destroyed). None is needed: the
      connections of a deleted object and its children (timers) go with it.
    """
    _undoing = None  # type: Optional[_Undoing]

    def undo_when_gone(self) -> None:
        assert self._undoing is None
        self._undoing = _Undoing(self)

    def on_destroy(self) -> None:
        raise NotImplementedError()

    def __del__(self):
        undoing = self._undoing
        if undoing is not None and undoing.claim() is not None:
            self.on_destroy()


class _Relay(QObject):
    """The events of all listeners go through this one object, which is never deleted.

    Platurum (BR-760): the asyncio thread emitted a signal of the listener itself, and crashed when the GUI thread was
    deleting that very object.
    """
    deliver = pyqtSignal(object, object, object)  # a _Delivery, the handler, the arguments of the event

    def __init__(self):
        super().__init__()
        self.deliver.connect(self._deliver)

    @pyqtSlot(object, object, object)
    def _deliver(self, delivery: '_Delivery', func: Callable, args: tuple) -> None:
        listener = delivery.listener()
        if listener is None or sip.isdeleted(listener) or listener._delivery is not delivery:
            return  # gone, or unregistered while the event was on its way (it may have registered again since)
        func(listener, *args)


class _Delivery:
    """one registration of one listener"""

    def __init__(self, relay: _Relay, listener: 'QtEventListener'):
        self.relay = relay
        self.listener = weakref.ref(listener)


_relay = None  # type: Optional[_Relay]


def _relay_for(listener: QObject) -> _Relay:
    """The relay, on the thread of the listener. That is the GUI thread, so the app has one relay; it is made again only when
    a test runs the next application on another thread."""
    global _relay
    thread = QObject.thread(listener)  # not listener.thread(): ElectrumWindow has a field of that name
    relay_thread = _relay.thread() if _relay is not None else None  # (None also when its thread has ended)
    if relay_thread is None or sip.unwrapinstance(relay_thread) != sip.unwrapinstance(thread):
        _relay = _Relay()
        _relay.moveToThread(thread)
        # PyQt deletes the objects that Python owns with the application; an event may still come after that
        sip.transferto(_relay, None)
    return _relay


class QtEventListener(UndoneWhenGone, EventListener):
    _delivery = None  # type: Optional[_Delivery]  # the registration in force

    def register_callbacks(self):
        self._delivery = _Delivery(_relay_for(self), self)
        EventListener.register_callbacks(self)

    def unregister_callbacks(self):
        self._delivery = None  # events on their way are not delivered any more
        EventListener.unregister_callbacks(self)

    def __del__(self):
        try:
            UndoneWhenGone.__del__(self)
        finally:
            EventListener.__del__(self)


# decorator for members of the QtEventListener class
def qt_event_listener(func):
    func = event_listener(func)

    @wraps(func)
    def decorator(self, *args):
        # runs in the asyncio thread. The GUI thread might be destroying us at this moment, so no signal of ours is
        # emitted here (nor any other Qt method of ours called), see _Relay
        delivery = self._delivery
        if delivery is not None:
            delivery.relay.deliver.emit(delivery, func, args)
    return decorator


def break_qt_network() -> None:
    """Poor man's attempt at disabling Qt's networking functionality at runtime.

    If Qt managed to make network requests, those would use its own SSL cert store,
    would not go through the user-configured proxy, etc.
    """
    try:
        import PyQt6.QtNetwork
    except ImportError as e:
        _logger.debug("QtNetwork module not available? No need to runtime-disable it then.")
        return
    from PyQt6.QtNetwork import QNetworkProxy
    proxy = QNetworkProxy()
    # FIXME localhost as destination seems to be exempt from the proxy, so this approach still
    #  lets through network requests to localhost. This is not intended but accepted for now.
    proxy.setType(QNetworkProxy.ProxyType.Socks5Proxy)
    proxy.setHostName("127.0.0.1")
    proxy.setPort(1)
    # Remove all proxy capabilities, so QtNetwork requests
    # fail back before even trying to connect to the proxy:
    proxy.setCapabilities(QNetworkProxy.Capability(0))
    QNetworkProxy.setApplicationProxy(proxy)
