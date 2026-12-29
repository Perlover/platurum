"""The scanner of a computer: the picture of its camera with «Paste» on it, and a field where there is no picture.

The REAL app in a process of its own, as test_qml_desktop_base starts it (its driver, up to the scenes): the real Daemon,
ElectrumGui, main.qml, ScanDialog, clipboard and QRParser; offscreen Qt, no network.
- No camera is where the cells run, so the QML module QtMultimedia is a stand-in for most of them (CAMERA_MODULE): the names
  and values the app uses, driven by `world`. Its VideoOutput has a real QVideoSink and paints the frames; frames come only
  from a camera that is on, and a camera that is switched off sends an empty one, as Qt does (measured with the real module).
- TestRealModule: the real QtMultimedia, without a camera, and frames put into the sink of its real VideoOutput.
- The reader of the codes is a stand-in as well (Reader): it finds the square of a code in the part of the picture it is told
  to look at and compares its modules with those of the texts it knows. TestRealLibrary repeats the reading with zxing-cpp,
  where that library is installed.
- The phone is the same app without the option of a computer.
Not measured here: a real camera (a busy one, one that is pulled out, its light), Wayland and X11, a picture drawn by a GPU.
Expected values: written by hand.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from electrum import qrreader

from tests.qml import test_qml_desktop_base as base

ROOT = base.ROOT

CAMERA_MODULE = {
    'qmldir': 'module QtMultimedia\n' + ''.join(f'{x} 6.0 {x}.qml\n' for x in (
        'VideoOutput', 'MediaDevices', 'Camera', 'CameraDevice', 'CaptureSession', 'ImageCapture')),
    'VideoOutput.qml': '''
import QtQuick
import Stand
Picture { enum FillMode { Stretch, PreserveAspectFit, PreserveAspectCrop } }
''',
    'MediaDevices.qml': '''
import QtQuick
import Stand
QtObject {
    readonly property var videoInputs: World.cameras
    readonly property var defaultVideoInput: World.cameras.length > 0 ? World.cameras[0] : ({ id: '', description: '' })
}
''',
    'Camera.qml': '''
import QtQuick
import Stand
QtObject {
    id: camera
    property var cameraDevice
    property bool active: false
    property point customFocusPoint
    signal errorOccurred(int error, string errorString)
    readonly property string _on: active ? String(cameraDevice.id) : ''
    on_OnChanged: World.switched(_on)
    property Connections _world: Connections {
        target: World
        function onBroke() { camera.errorOccurred(1, 'cannot open') }
    }
}
''',
    'CameraDevice.qml': 'import QtQuick\nQtObject { enum Position { UnspecifiedPosition, BackFace, FrontFace } }\n',
    'CaptureSession.qml': 'import QtQuick\nQtObject { property var videoOutput; property var imageCapture; property var camera }\n',
    'ImageCapture.qml': '''
import QtQuick
QtObject { property bool readyForCapture: false; signal imageAvailable(int requestId, var frame); function capture() {} }
''',
}
# a module of the same name whose types do not load, before the real one (an empty one does not hide the real one)
NO_MODULE = {name: text if name == 'qmldir' else 'import QtQuick\nimport NoSuchModule\nItem { }\n'
             for name, text in CAMERA_MODULE.items()}

PRELUDE = r'''
import json, sys
args = json.loads(sys.argv[3])
sys.path.insert(0, sys.argv[1])
if args['module'] == 'none':
    sys.modules['PyQt6.QtMultimedia'] = None   # (PyQt6 without that part of it)
import logging
import qrcode
from PyQt6.QtCore import QObject, QRectF, pyqtProperty, pyqtSignal, pyqtSlot
from PyQt6.QtGui import QColor, QImage, QPainter
from PyQt6.QtQml import qmlRegisterSingletonInstance, qmlRegisterType
from PyQt6.QtQuick import QQuickPaintedItem
from electrum import qrreader
from electrum.qrreader import zxing
from electrum.qrreader.abstract_base import AbstractQrCodeReader, QrCodeResult

SECRET = 'cN9spWsvaxA8taS7DFMxnk1yJD2gaF2PX1npuTpy3vuZFJdwavaw'
OTHER = 'bcrt1qg84kmezl3xxndhf6ge5kl8qfa7w4rqtr0qcmw0'
logged = []


class Keep(logging.Handler):
    def emit(self, record):
        logged.append(self.format(record))


logging.getLogger('electrum').setLevel(logging.DEBUG)
logging.getLogger('electrum').addHandler(Keep())


def modules_of(text):
    code = qrcode.QRCode(border=0, error_correction=qrcode.constants.ERROR_CORRECT_M)
    code.add_data(text)
    code.make(fit=True)
    return code.get_matrix()


def picture(text=None, x=0, y=0, box=6, size=(1280, 720)):
    """a light frame with the code of `text` on it, its top left corner at x, y"""
    image = QImage(*size, QImage.Format.Format_RGB32)
    image.fill(QColor('#c8d0e0'))
    if text is not None:
        rows = modules_of(text)
        painter = QPainter(image)
        painter.fillRect(x - 4 * box, y - 4 * box, (len(rows) + 8) * box, (len(rows) + 8) * box, QColor('white'))
        for j, row in enumerate(rows):
            for i, dark in enumerate(row):
                if dark:
                    painter.fillRect(x + i * box, y + j * box, box, box, QColor('black'))
        painter.end()
    return image


class Reader(AbstractQrCodeReader):
    """a stand-in of zxing-cpp: the darkest square of the part it is given is a code it knows, or nothing"""
    looked_at = []

    def read_qr_code(self, buffer, buffer_size, rowlen_bytes, width, height, frame_id=-1, *, crop=None):
        import ctypes
        Reader.looked_at.append([width, height, list(crop) if crop else None])
        data = ctypes.string_at(buffer, buffer_size)
        left, top, w, h = crop or (0, 0, width, height)
        rows = [data[(top + j) * rowlen_bytes + left:(top + j) * rowlen_bytes + left + w] for j in range(h)]
        dark = [(j, [i for i, value in enumerate(row) if value < 60]) for j, row in enumerate(rows) if min(row) < 60]
        if not dark:
            return []
        y0, y1 = dark[0][0], dark[-1][0] + 1
        x0, x1 = min(line[0] for _j, line in dark), max(line[-1] for _j, line in dark) + 1
        for text in (SECRET, OTHER):
            matrix = modules_of(text)
            n = len(matrix)
            if x1 - x0 != y1 - y0 or (x1 - x0) % n:
                continue
            box = (x1 - x0) // n
            seen = [[rows[y0 + j * box + box // 2][x0 + i * box + box // 2] < 60 for i in range(n)] for j in range(n)]
            if seen == matrix:
                return [QrCodeResult(text.encode(), (0, 0), [(0, 0)] * 4)]
        return []


if args['reader'] == 'stand-in':
    qrreader.get_qr_reader = Reader
elif args['reader'] == 'none':
    zxing.LIBZXING = None
import electrum.gui.qml.qeqr   # (it takes get_qr_reader by its name)


class World(QObject):
    """the cameras of the computer"""
    camerasChanged = pyqtSignal()
    broke = pyqtSignal()

    def __init__(self):
        super().__init__()
        self._cameras, self.log, self.on, self.item, self.sink, self.refusing = [], [], '', None, None, False

    @pyqtProperty('QVariantList', notify=camerasChanged)
    def cameras(self):
        return self._cameras

    def plug(self, *names):
        self._cameras = [{'id': '/dev/' + name, 'description': 'Camera ' + name, 'position': 0} for name in names]
        self.camerasChanged.emit()

    @pyqtSlot(str)
    def switched(self, device):
        """what the log keeps: '/dev/a' when that camera went on, '' when none is on any more"""
        self.on = device
        self.log.append(device)
        if device and self.refusing:   # it says so at once, while it is being switched on
            self.broke.emit()
        if not device and self.sink is not None:
            self.sink.setVideoFrame(QVideoFrame())

    def show(self, image):
        assert self.on, 'the camera is off'
        self.sink.setVideoFrame(QVideoFrame(image))


world = World()
if args['module'] == 'stand-in':
    from PyQt6.QtMultimedia import QVideoFrame, QVideoSink

    class Picture(QQuickPaintedItem):
        fillModeChanged = pyqtSignal()

        def __init__(self, parent=None):
            super().__init__(parent)
            self._sink, self._mode = QVideoSink(self), 1
            self._sink.videoFrameChanged.connect(lambda _frame: self.update())
            world.item, world.sink = self, self._sink

        @pyqtProperty(QVideoSink, constant=True)
        def videoSink(self):
            return self._sink

        @pyqtProperty(int, notify=fillModeChanged)
        def fillMode(self):
            return self._mode

        @fillMode.setter
        def fillMode(self, mode):
            self._mode = mode

        def paint(self, painter):
            image = self._sink.videoFrame().toImage()
            whole = QRectF(0, 0, self.width(), self.height())
            if image.isNull():
                painter.fillRect(whole, QColor('black'))
                return
            scales = self.width() / image.width(), self.height() / image.height()
            scale = max(scales) if self._mode == 2 else min(scales)
            w, h = image.width() * scale, image.height() * scale
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            painter.setClipRect(whole)
            painter.drawImage(QRectF((self.width() - w) / 2, (self.height() - h) / 2, w, h), image)

    qmlRegisterType(Picture, 'Stand', 1, 0, 'Picture')
    qmlRegisterSingletonInstance('Stand', 1, 0, 'World', world)
'''

SCENES = r'''
from PyQt6.QtGui import QGuiApplication

clipboard = QGuiApplication.clipboard()
V = Qt.Key.Key_V


def everything():
    """the items of the window, its dialogs among them"""
    return list(items(window.contentItem().parentItem() or window.contentItem()))


def shown(name):
    found = [i for i in everything() if i.objectName() == name and i.isVisible()]
    assert len(found) <= 1, (name, found)
    return found[0] if found else None


NAMES = ('pasteOnPicture', 'cameraChoice', 'waiting', 'why', 'field', 'next', 'pasteInForm', 'toCamera')


def names():
    """what of the scanner is on the screen"""
    return [n for n in NAMES if shown(n) is not None]


def place(name):
    item = shown(name)
    r = item.mapRectToScene(QRectF(0, 0, item.width(), item.height()))
    return [r.left(), r.top(), r.right(), r.bottom()]


def click(name):
    left, top, right, bottom = place(name)
    QTest.mouseClick(window, Qt.MouseButton.LeftButton, NONE, QPoint(round((left + right) / 2), round((top + bottom) / 2)))
    pump(0.05)


def double_click(name='pasteOnPicture'):
    left, top, right, bottom = place(name)
    at = QPoint(round((left + right) / 2), round((top + bottom) / 2))
    for _ in range(2):
        QTest.mouseClick(window, Qt.MouseButton.LeftButton, NONE, at)
        paste_key()


def scan_dialogs():
    return js('app.activeDialogs.filter(function(d) { return d.hint !== undefined }).length')


def open_scanner(hint='Scan a private key', **properties):
    """as the callers do it; what it found is kept in window.found, and the window closes then, as theirs do"""
    window.found = []
    window.scanner = d = js('app.scanDialog.createObject(app, %s)' % json.dumps(dict(hint=hint, **properties)))

    def on_found(text):
        window.found.append(text)
        d.close()
        window.going = names()
    d.foundText.connect(on_found)
    js_of(d, 'open()')
    window.at_once = focused()   # no event was handled since
    assert pump(5, lambda: d.property('opened')), 'the scanner did not open'
    return d


def focused():
    """the part of the scanner that has the focus"""
    item = window.activeFocusItem()
    while item is not None and item.objectName() not in NAMES:
        item = item.parentItem()
    return item.objectName() if item is not None else None


def desk():
    return [i for i in everything() if i.property('patience') is not None][0]


def close_scanner():
    js('(function() { app.activeDialogs.slice().forEach(function(d) { d.close() }) })()')
    assert pump(5, lambda: js('app.activeDialogs.length') == 0)
    pump(0.4)


def ends():
    """found, the camera, the windows left open, a moment after the scanner closed"""
    assert pump(5, lambda: scan_dialogs() == 0), 'the scanner is still open'
    pump(0.3)
    return [list(window.found), world.on]


def paste_key(modifiers=CTRL, key=V):
    # (through the window system, or a shortcut does not hear it)
    QTest.keyClick(window, key, modifiers)
    pump(0.05)


def why():
    note = shown('why')
    return note.property('text') if note is not None else ''


def shot(name):
    if args.get('shots'):
        pump(0.4)
        window.grabWindow().save(os.path.join(args['shots'], name + '.png'))


def the_picture():
    out = {}
    world.plug('a')
    clipboard.setText(OTHER)
    open_scanner()
    out['before a frame'] = [names(), world.on, focused(), window.at_once]
    shot('waiting')
    world.show(picture())
    pump(0.3)
    out['a frame'] = [names(), list(window.found)]
    at = world.item.mapRectToScene(QRectF(0, 0, world.item.width(), world.item.height()))
    header = window.scanner.property('header')
    out['its place'] = [at.left(), at.top() - header.height(), at.right(), at.bottom()]
    seen = window.grabWindow()
    out['its pixels'] = [seen.pixelColor(*p).name() for p in ((3, 200), (476, 200), (3, 796), (240, 400))]
    shot('picture')
    # a code in each corner of the frame, and in the middle
    out['codes'], Reader.looked_at = {}, []
    side = 6 * len(modules_of(SECRET))
    for where, x, y in (('left top', 30, 30), ('right bottom', 1280 - side - 30, 720 - side - 30), ('middle', 540, 260)):
        world.show(picture(SECRET, x, y))
        out['codes'][where] = ends()
        open_scanner()
    out['looked at'] = list(Reader.looked_at)
    # one more frame with the code while the window goes away finds nothing more
    world.show(picture(SECRET, 30, 30))
    world.show(picture(SECRET, 30, 30))
    out['twice'] = ends()
    return out


def pasting():
    out = {}
    world.plug('a')
    clipboard.setText('  ' + OTHER + '\n')
    for how, act in (('click', lambda: click('pasteOnPicture')), ('Enter', lambda: press(RETURN)),
                     ('Space', lambda: press(SPACE)), ('Ctrl+V', paste_key),
                     ('Shift+Insert', lambda: paste_key(SHIFT, Qt.Key.Key_Insert)),
                     ('twice', lambda: (press(RETURN), press(RETURN))), ('double click', double_click)):
        open_scanner()
        act()
        out[how] = ends()
    out['while it goes'] = window.going
    # the key that opened it is still held
    open_scanner()
    send(QEvent.Type.KeyPress, RETURN, NONE, True)
    pump(0.2)
    out['held'] = [list(window.found), scan_dialogs()]
    # nothing to paste: the field
    clipboard.setText(' \n ')
    paste_key()
    out['empty'] = [list(window.found), names(), why(), focused(), world.on]
    shot('field after an empty clipboard')
    out['empty, again'] = [click('pasteInForm'), why(), scan_dialogs()][1:]
    # typing there; Enter goes to the button, Enter presses it
    shown('field').property('textArea').forceActiveFocus()
    press(RETURN)
    out['Enter, nothing typed'] = [focused(), list(window.found)]
    for c in 'abc':
        QTest.keyClick(window, c)
    out['typed'] = [shown('field').property('text'), window.scanner.property('holdsInput'), shown('next').isEnabled()]
    press(RETURN)
    out['Enter, typed'] = [focused(), list(window.found), shown('field').property('text')]
    press(RETURN)
    out['Enter on it'] = ends()
    # a multi-line text goes into the field as it is, by the field's own Ctrl+V
    clipboard.setText('')
    open_scanner()
    paste_key()
    clipboard.setText('one\ntwo')
    paste_key()
    out['in the field'] = [shown('field').property('text'), list(window.found)]
    press(TAB)
    out['Tab'] = [focused(), shown('field').property('text')]
    order = []
    for _ in range(2):
        press(TAB)
        order.append(focused())
    out['Tab goes on'] = order
    press(RETURN)
    out['back to the camera'] = [names(), focused(), world.on, why()]
    close_scanner()
    return out


def no_picture():
    out = {}
    # nothing is plugged in
    world.plug()
    open_scanner()
    out['no camera'] = [names(), why(), focused(), window.at_once, list(world.log)]
    shot('no camera')
    world.plug('a')
    pump(0.1)   # (the new button gets its place)
    out['one is plugged in'] = [names(), world.on]
    click('toCamera')
    out['looked at'] = [names(), world.on, focused()]
    world.show(picture())
    pump(0.1)
    # ... and out
    world.plug()
    pump(0.1)
    out['unplugged'] = [names(), why(), focused(), world.on]
    close_scanner()
    # busy
    world.plug('a')
    open_scanner()
    world.broke.emit()
    pump(0.1)
    out['busy'] = [names(), why(), focused(), world.on]
    shot('busy')
    close_scanner()
    # it goes on and gives nothing
    open_scanner()
    desk().setProperty('patience', 300)
    world.show(picture())
    pump(0.15)
    out['patient'] = names()
    pump(3, lambda: shown('field') is not None)
    out['silent'] = [names(), why(), world.on]
    close_scanner()
    # it refuses while it is being switched on
    world.refusing = True
    open_scanner()
    pump(0.1)
    out['refuses at once'] = [names(), world.on, focused(), [x for x in logged if 'inding loop' in x]]
    world.refusing = False
    click('toCamera')
    out['and works later'] = [names(), world.on]
    close_scanner()
    return out


def front(is_ours):
    import ctypes
    from PyQt6.QtCore import QLibraryInfo
    gui_ = ctypes.CDLL(os.path.join(QLibraryInfo.path(QLibraryInfo.LibraryPath.LibrariesPath), 'libQt6Gui.so.6'))
    tell = getattr(gui_, '_ZN22QWindowSystemInterface29handleApplicationStateChangedINS_19SynchronousDeliveryEEEv'
                         'N2Qt16ApplicationStateEb')
    tell.argtypes, tell.restype = [ctypes.c_int, ctypes.c_bool], None
    state = Qt.ApplicationState.ApplicationActive if is_ours else Qt.ApplicationState.ApplicationInactive
    tell(state.value, False)
    pump(0.2)
    assert app.applicationState() == state


def light():
    """when the camera is on"""
    out = {}
    world.plug('a')
    out['closed'] = world.on
    open_scanner()
    out['open'] = world.on
    window.showMinimized()
    pump(0.3)
    out['minimised'] = world.on
    window.showNormal()
    window.requestActivate()
    pump(1, lambda: window.isActive() and world.on != '')
    out['again'] = world.on
    # the window is there, and the program in front is another one (a call of Qt's own way in for a platform: the offscreen one
    # has no other programs)
    front(False)
    out['another program in front'] = [window.isVisible(), world.on]
    front(True)
    out['and back'] = world.on
    close_scanner()
    out['closed again'] = world.on
    open_scanner()
    js('app.goBack()')
    out['goBack'] = ends()
    return out


def radio(n):
    """presses the n-th line of the choice of a camera; the lines as they were"""
    click('cameraChoice')
    pump(0.5)
    rows = [i for i in everything() if i.inherits('QQuickRadioDelegate') and i.isVisible()]
    lines = [[i.property('text'), i.property('checked')] for i in rows]
    shot('choice of a camera')
    at = rows[n].mapRectToScene(QRectF(0, 0, rows[n].width(), rows[n].height())).center()
    QTest.mouseClick(window, Qt.MouseButton.LeftButton, NONE, QPoint(round(at.x()), round(at.y())))
    assert pump(5, lambda: js('app.activeDialogs.length') == 1), 'the choice is still open'
    return lines


def several():
    out = {}
    world.plug('a', 'b')
    open_scanner()
    world.show(picture())
    pump(0.1)
    out['two'] = [names(), world.on]
    a, b = place('pasteOnPicture'), place('cameraChoice')
    out['apart'] = a[2] <= b[0] or a[3] <= b[1]
    shot('two cameras')
    out['offered'] = radio(1)
    out['chosen'] = [world.on, names()]
    world.show(picture(SECRET, 30, 30))
    out['read'] = ends()
    open_scanner()
    radio(1)
    world.plug('a')   # the one in use is pulled out
    pump(0.1)
    out['the other one goes on'] = [world.on, names()]
    close_scanner()
    out['closed'] = world.on
    return out


def small():
    """the smallest window, the largest text, a long hint: where everything stands"""
    out = {}
    window.setProperty('width', 400)
    window.setProperty('height', 480)
    js('Config.m3TextScale = 150')
    world.plug('a', 'b')
    clipboard.setText('')
    open_scanner('Scan an Invoice, an Offer, an Address, an LNURL, a PSBT or a Channel Backup')
    pump(0.3)
    top = window.scanner.property('header').height()
    inside = lambda r: r[0] >= 0 and r[2] <= 400 and r[1] >= top and r[3] <= 480
    apart = lambda a, b: a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1]

    def look(*names_):
        r = [place(n) for n in names_]
        return [[inside(x) for x in r], all(apart(a, b) for i, a in enumerate(r) for b in r[:i])]
    out['picture'] = look('hint', 'pasteOnPicture', 'cameraChoice')
    shot('small, large text')
    paste_key()
    pump(0.3)
    out['field'] = look('why', 'field', 'next')
    r = [place(n) for n in ('next', 'pasteInForm', 'toCamera')]
    out['its buttons'] = [all(x[0] >= 0 and x[2] <= 400 for x in r), apart(r[0], r[1]) and apart(r[1], r[2])]
    shot('small, large text, field')
    close_scanner()
    js('Config.m3TextScale = 100')
    window.setProperty('width', 480)
    window.setProperty('height', 800)
    pump(0.2)
    return out


def callers():
    """two of the places that scan, as they are: the button of the Wallet tab, and the keys to sweep"""
    out = {}
    world.plug('a')
    clipboard.setText(OTHER)
    scan = [i for i in items(page()) if i.property('text') == 'Scan QR code' and i.isVisible()][0]
    scan.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    press(RETURN)
    assert pump(5, lambda: scan_dialogs() == 1 and shown('pasteOnPicture') is not None), 'no scanner'
    pump(0.4)
    paste_key()
    pump(10, lambda: scan_dialogs() == 0 and page().property('m3InvoicePage') is True)
    out['pay'] = [js('app.stack.currentItem.invoice.address'), world.on]
    js('app.stack.pop(null, 0)')
    still()
    sweep = js("Qt.createComponent(Qt.resolvedUrl('SweepDialog.qml')).createObject(app)")
    js_of(sweep, 'open()')
    assert pump(5, lambda: sweep.property('opened'))
    button = [i for i in everything() if i.property('tooltip') == 'Scan QR code' and i.isVisible()][0]
    button.forceActiveFocus(Qt.FocusReason.TabFocusReason)
    press(RETURN)
    assert pump(5, lambda: scan_dialogs() == 1 and world.on != ''), 'no scanner over the sweep'
    pump(0.4)
    world.show(picture(SECRET, 30, 30))
    assert pump(5, lambda: scan_dialogs() == 0)
    out['sweep'] = [i.property('text') for i in items(sweep.property('contentItem')) if i.property('placeholderText')
                    is not None and i.property('placeholderHeight') is not None]
    close_scanner()
    return out


def in_the_log():
    """the texts that were scanned, pasted and typed above"""
    whole = '\n'.join(logged)
    return {'lines': len(logged) > 0, 'control': 'qrscan of the log cell' in whole, 'secret': SECRET in whole}


def log_():
    world.plug('a')
    js("console.log('qrscan of the log cell')")
    open_scanner()
    world.show(picture(SECRET, 30, 30))
    found = [ends()[0]]
    clipboard.setText(SECRET)
    open_scanner()
    paste_key()
    found.append(ends()[0])
    clipboard.setText('')
    open_scanner()
    paste_key()
    shown('field').setProperty('text', SECRET)
    click('next')
    found.append(ends()[0])
    return [found, in_the_log()]


def phone():
    out = {}
    world.plug('a')
    clipboard.setText(OTHER)
    open_scanner()
    out['open'] = [names(), world.on, window.scanner.property('holdsInput')]
    world.show(picture())
    paste_key()
    press(RETURN)
    out['the keys of a computer'] = [list(window.found), scan_dialogs()]
    shot('phone')
    Reader.looked_at = []
    world.show(picture(SECRET, 30, 30))   # beside the square of the phone's scanner
    pump(0.5)
    out['a corner'] = [list(window.found), list(Reader.looked_at)]
    world.show(picture(SECRET, 540, 260))
    out['the middle'] = ends()
    open_scanner()
    js('app.goBack()')
    out['back'] = ends()
    return out


def no_scanner():
    """the parts of the program that read a camera are not there: what is seen, and that it goes on"""
    out = {}
    # 1: ready, 3: an error
    out['the file of the camera'] = js("Qt.createComponent(Qt.resolvedUrl('controls/M3ScanCamera.qml')).status")
    clipboard.setText(SECRET)
    open_scanner()
    out['open'] = [names(), why(), focused()]
    paste_key()
    out['the field pastes'] = [shown('field').property('text'), list(window.found)]
    press(RETURN)
    press(RETURN)
    out['found'] = ends()[0]
    return out


def real_module():
    out = {}
    open_scanner()
    out['open'] = [names(), why(), focused()]
    close_scanner()
    from PyQt6.QtMultimedia import QVideoFrame
    holder = js('Qt.createQmlObject(%s, app.contentItem, %s)' % (json.dumps("""
import QtQuick
import org.electrum
import "components_m3/controls"
Item {
    id: holder
    width: 320; height: 240
    property var found: []
    property int frames: 0
    property alias camera: camera
    M3ScanCamera { id: camera; anchors.fill: parent; active: true; onFrame: holder.frames++ }
    QRParser { id: qr; wholeFrame: true; videoSink: camera.videoSink; onDataChanged: holder.found = holder.found.concat([data]) }
}"""), json.dumps(beside_the_app())))
    camera = holder.property('camera')
    sink = camera.property('videoSink')
    sink = sink.toVariant() if hasattr(sink, 'toVariant') else sink
    listed = lambda name: (lambda v: v.toVariant() if hasattr(v, 'toVariant') else v)(name)
    out['cameras'] = [listed(camera.property('cameras')), camera.property('current')]
    out['before'] = [camera.property('picture'), holder.property('frames')]
    sink.setVideoFrame(QVideoFrame(picture()))
    out['a frame'] = [camera.property('picture'), holder.property('frames')]
    sink.setVideoFrame(QVideoFrame())   # as a camera that stops
    out['an empty frame'] = holder.property('frames')
    pump(5, lambda: len(Reader.looked_at) == 1)
    pump(0.1)
    sink.setVideoFrame(QVideoFrame(picture(SECRET, 30, 30)))
    pump(5, lambda: len(listed(holder.property('found'))) == 1)
    out['found'] = listed(holder.property('found'))
    return out


def run():
    pump(60, lambda: page() is not None and js('app.stack.get(0).m3WalletRoot === true') and not js('app.stack.busy'))
    pump(1)
    close_dialogs()
    if args.get('size'):
        window.setProperty('width', args['size'][0])
        window.setProperty('height', args['size'][1])
    if args.get('dark'):
        js("Config.m3Theme = 'dark'")
    window.requestActivate()
    assert pump(5, window.isActive)
    out, stopped = {}, ''
    for what in args['what']:
        try:
            out[what] = globals()[what]()
        except Exception:   # the other parts still say what they see
            stopped += what + ': ' + traceback.format_exc()
            close_scanner()
    return dict(out, stopped=stopped) if stopped else out


try:
    result = run()
except Exception:
    result = {'stopped': traceback.format_exc()}
print('JSON ' + json.dumps({'result': result, 'crashes': crashes}), flush=True)
os._exit(0)
'''


def play(*what, desktop=True, module='stand-in', reader='stand-in', **more):
    folder = tempfile.mkdtemp()
    imports = os.path.join(folder, 'imports', 'QtMultimedia')
    os.makedirs(imports)
    for name, text in {'stand-in': CAMERA_MODULE, 'none': NO_MODULE, 'real': {}}[module].items():
        with open(os.path.join(imports, name), 'w', encoding='utf-8') as f:
            f.write(text)
    args = dict(what=what, options={'desktop': True} if desktop else {}, module=module, reader=reader, **more)
    env = dict(os.environ, QT_QPA_PLATFORM='offscreen', LANGUAGE='en', LANG='C.UTF-8', HOME=folder)
    if module != 'real':
        env['QML_IMPORT_PATH'] = os.path.dirname(imports)
    driver, scenes, _rest = base._DRIVER.partition('\ndef widths():')
    assert scenes, 'the driver of test_qml_desktop_base has no widths() any more'
    try:
        proc = subprocess.run([sys.executable, '-c', PRELUDE + driver + SCENES, ROOT, folder, json.dumps(args)], cwd=ROOT,
                              capture_output=True, text=True, timeout=300, env=env)
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
    if not lines:
        raise AssertionError(f'the app failed (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-5000:]}')
    out = json.loads(lines[-1][5:])
    if 'stopped' in out['result'] or out['crashes']:
        raise AssertionError(json.dumps(out, indent=1)[:6000].replace('\\n', '\n') + proc.stderr[-4000:])
    return out['result']


SECRET = 'cN9spWsvaxA8taS7DFMxnk1yJD2gaF2PX1npuTpy3vuZFJdwavaw'
OTHER = 'bcrt1qg84kmezl3xxndhf6ge5kl8qfa7w4rqtr0qcmw0'
FIELD = ['why', 'field', 'next', 'pasteInForm']
OFF = ''


class TestThePicture(unittest.TestCase):

    maxDiff = None

    @classmethod
    def setUpClass(cls):
        cls.seen = play('the_picture', 'pasting', 'several', 'small', 'callers')

    def test_it_takes_all_of_the_room(self):
        seen = self.seen['the_picture']
        self.assertEqual([['pasteOnPicture', 'waiting'], '/dev/a', 'pasteOnPicture', 'pasteOnPicture'],
                         seen['before a frame'])
        self.assertEqual([['pasteOnPicture'], []], seen['a frame'])
        self.assertEqual([0, 0, 480, 800], seen['its place'])
        self.assertEqual(['#c8d0e0', '#c8d0e0', '#c8d0e0', '#c8d0e0'], seen['its pixels'])

    def test_a_code_anywhere_in_the_frame(self):
        seen = self.seen['the_picture']
        self.assertEqual({'left top': [[SECRET], OFF], 'right bottom': [[SECRET], OFF], 'middle': [[SECRET], OFF]},
                         seen['codes'])
        self.assertEqual([[1280, 720, None]] * 3, seen['looked at'])
        self.assertEqual([[SECRET], OFF], seen['twice'])

    def test_paste(self):
        seen = self.seen['pasting']
        for how in ('click', 'Enter', 'Space', 'Ctrl+V', 'Shift+Insert', 'twice', 'double click'):
            with self.subTest(how=how):
                self.assertEqual([[OTHER], OFF], seen[how])
        self.assertEqual([], seen['while it goes'])   # nothing to press, and no field for a moment
        self.assertEqual([[], 1], seen['held'])

    def test_nothing_to_paste(self):
        seen = self.seen['pasting']
        self.assertEqual([[], [*FIELD, 'toCamera'], 'Clipboard is empty', 'field', OFF], seen['empty'])
        self.assertEqual(['Clipboard is empty', 1], seen['empty, again'])
        self.assertEqual(['field', []], seen['Enter, nothing typed'])
        self.assertEqual(['abc', True, True], seen['typed'])
        self.assertEqual(['next', [], 'abc'], seen['Enter, typed'])
        self.assertEqual([['abc'], OFF], seen['Enter on it'])

    def test_the_keys_of_the_field(self):
        seen = self.seen['pasting']
        self.assertEqual(['one\ntwo', []], seen['in the field'])
        self.assertEqual(['next', 'one\ntwo'], seen['Tab'])
        self.assertEqual(['pasteInForm', 'toCamera'], seen['Tab goes on'])
        self.assertEqual([['pasteOnPicture', 'waiting'], 'pasteOnPicture', '/dev/a', ''], seen['back to the camera'])

    def test_several_cameras(self):
        seen = self.seen['several']
        both = ['pasteOnPicture', 'cameraChoice']
        self.assertEqual([both, '/dev/a'], seen['two'])
        self.assertIs(True, seen['apart'])
        self.assertEqual([['Camera a', True], ['Camera b', False]], seen['offered'])
        self.assertEqual(['/dev/b', [*both, 'waiting']], seen['chosen'])
        self.assertEqual([[SECRET], OFF], seen['read'])
        self.assertEqual(['/dev/a', ['pasteOnPicture', 'waiting']], seen['the other one goes on'])
        self.assertEqual(OFF, seen['closed'])

    def test_the_smallest_window_and_the_largest_text(self):
        self.assertEqual({'picture': [[True, True, True], True], 'field': [[True, True, True], True],
                          'its buttons': [True, True]}, self.seen['small'])

    def test_the_places_that_scan(self):
        self.assertEqual({'pay': [OTHER, OFF], 'sweep': [SECRET + '\n']}, self.seen['callers'])


class TestTheCamera(unittest.TestCase):

    maxDiff = None

    @classmethod
    def setUpClass(cls):
        cls.seen = play('no_picture', 'light', 'log_')

    def test_no_camera(self):
        seen = self.seen['no_picture']
        self.assertEqual([FIELD, 'No camera found. Paste the code instead.', 'field', 'field', []], seen['no camera'])
        self.assertEqual([[*FIELD, 'toCamera'], OFF], seen['one is plugged in'])
        self.assertEqual([['pasteOnPicture', 'waiting'], '/dev/a', 'pasteOnPicture'], seen['looked at'])

    def test_a_camera_that_stops(self):
        seen = self.seen['no_picture']
        self.assertEqual([FIELD, 'The camera is disconnected. Paste the code instead.', 'field', OFF], seen['unplugged'])
        broken = 'The camera does not work. Another program may be using it. Paste the code instead.'
        self.assertEqual([[*FIELD, 'toCamera'], broken, 'field', OFF], seen['busy'])
        self.assertEqual(['pasteOnPicture'], seen['patient'])
        self.assertEqual([[*FIELD, 'toCamera'], broken, OFF], seen['silent'])
        self.assertEqual([[*FIELD, 'toCamera'], OFF, 'field', []], seen['refuses at once'])
        self.assertEqual([['pasteOnPicture', 'waiting'], '/dev/a'], seen['and works later'])

    def test_when_it_is_on(self):
        self.assertEqual({'closed': OFF, 'open': '/dev/a', 'minimised': OFF, 'again': '/dev/a',
                          'another program in front': [True, OFF], 'and back': '/dev/a', 'closed again': OFF,
                          'goBack': [[], OFF]}, self.seen['light'])

    def test_nothing_of_it_is_logged(self):
        found, log = self.seen['log_']
        self.assertEqual([[SECRET], [SECRET], [SECRET]], found)
        self.assertEqual({'lines': True, 'control': True, 'secret': False}, log)


class TestWithoutTheParts(unittest.TestCase):

    maxDiff = None
    EXPECTED = {'open': [FIELD, 'The camera cannot be used here. Paste the code instead.', 'field'],
                'the field pastes': [SECRET, []], 'found': [SECRET]}

    def test_no_library(self):
        """(in a program that ends in the constructor of QRParser, there is no answer at all)"""
        self.assertEqual({'no_scanner': {'the file of the camera': 1, **self.EXPECTED}}, play('no_scanner', reader='none'))

    def test_no_module(self):
        self.assertEqual({'no_scanner': {'the file of the camera': 3, **self.EXPECTED}}, play('no_scanner', module='none'))


class TestRealModule(unittest.TestCase):

    maxDiff = None

    def test_no_camera_and_frames_by_hand(self):
        self.assertEqual({
            'open': [FIELD, 'No camera found. Paste the code instead.', 'field'],
            'cameras': [[], ''], 'before': [False, 0], 'a frame': [True, 1], 'an empty frame': 1, 'found': [SECRET],
        }, play('real_module', module='real')['real_module'])


@unittest.skipUnless(qrreader.version_info()['libZXing.version'], 'zxing-cpp is not installed here')
class TestRealLibrary(unittest.TestCase):

    def test_a_code_anywhere_in_the_frame(self):
        seen = play('the_picture', reader='real')['the_picture']
        self.assertEqual({'left top': [[SECRET], OFF], 'right bottom': [[SECRET], OFF], 'middle': [[SECRET], OFF]},
                         seen['codes'])


class TestThePhone(unittest.TestCase):

    maxDiff = None

    def test_as_it_was(self):
        self.assertEqual({
            'open': [[], '/dev/a', False], 'the keys of a computer': [[], 1],
            'a corner': [[], [[1280, 720, [280, 0, 720, 720]]]], 'the middle': [[SECRET], OFF], 'back': [[], OFF],
        }, play('phone', desktop=False)['phone'])


if __name__ == '__main__':
    unittest.main()
