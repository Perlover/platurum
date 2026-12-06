"""Platurum (BR-458): the probe's file protocol (plan v1 P2). Started by testkit.start() only after its three gates.

The harness writes a command as <base>/cmd/<seq>.json (atomically: a dot file renamed); a QTimer on the GUI thread takes
the lowest seq every 200 ms, answers in <base>/out/<seq>.json (a temporary file replaced) and removes the command. The
harness reads the answer through run-as and deletes it. Every command only reads:
  hello   the gates' facts, the probe's version, the window's geometry and device pixel ratio
  tree    the visible items of the window (its overlay layer included): class, objectName, the plain text of
          text/displayText/placeholderText/title, checked, enabled, effective opacity, rectangle in scene coordinates
  taps    the presses the window received since an index (scene coordinates)
  loaded  for paths under the app directory: sha256 of the file; for modules: origin and loader class
Every reply carries `secure` (the app's secure-window flag). No command synthesises input or runs code it is given.
Log lines name the command and its outcome only — never a text of the screen (edit E6).
"""
import hashlib
import html
import json
import os
import re
import sys
import time

from PyQt6.QtCore import QEvent, QObject, QRectF, QTimer
from PyQt6.QtQuick import QQuickItem, QQuickWindow

POLL_MS = 200
TEXT_PROPERTIES = ('text', 'displayText', 'placeholderText', 'title')
_TAG = re.compile(r'<[^>]*>')


def plain(text) -> str:
    """the text a person reads: rich-text tags removed, entities decoded (StyledText labels carry <b>, &nbsp;)"""
    if text is None:
        return ''
    return html.unescape(_TAG.sub('', str(text)))


def file_sha256(path):
    try:
        with open(path, 'rb') as f:
            return hashlib.sha256(f.read()).hexdigest()
    except FileNotFoundError:
        return None


def confined(app_dir, rel):
    """the absolute path of `rel` inside app_dir, or None for an absolute path or one leaving it (plan check N2)"""
    if not rel or os.path.isabs(rel):
        return None
    full = os.path.normpath(os.path.join(app_dir, rel))
    if os.path.commonpath([full, os.path.normpath(app_dir)]) != os.path.normpath(app_dir):
        return None
    return full


def probe_version() -> str:
    here = os.path.dirname(os.path.abspath(__file__))
    h = hashlib.sha256()
    for name in sorted(os.listdir(here)):
        p = os.path.join(here, name)
        if os.path.isfile(p):
            h.update(name.encode() + b'\0')
            with open(p, 'rb') as f:
                h.update(f.read())
    return h.hexdigest()


def walk(window: QQuickWindow):
    """the visible items under the window's root item, depth first (an invisible item hides its subtree)"""
    out = []
    root = window.contentItem()

    def visit(item: QQuickItem, depth: int, opacity: float):
        if not item.isVisible():
            return
        op = opacity * item.opacity()
        r = item.mapRectToScene(QRectF(0, 0, item.width(), item.height()))
        node = {
            'id': len(out),
            'depth': depth,
            'class': item.metaObject().className(),
            'name': item.objectName(),
            'opacity': round(op, 3),
            'rect': [round(r.x(), 2), round(r.y(), 2), round(r.width(), 2), round(r.height(), 2)],
        }
        for prop in TEXT_PROPERTIES:
            v = item.property(prop)
            if isinstance(v, str) and v != '':
                node[prop] = plain(v)
        for prop in ('checked', 'enabled'):
            v = item.property(prop)
            if isinstance(v, bool):
                node[prop] = v
        out.append(node)
        for child in item.childItems():
            visit(child, depth + 1, op)

    if root is not None:
        visit(root, 0, 1.0)
    return out


class _TapFilter(QObject):
    def __init__(self, parent):
        super().__init__(parent)
        self.taps = []

    def eventFilter(self, obj, event):
        t = event.type()
        try:
            if t == QEvent.Type.TouchBegin:
                pts = event.points()
                if pts:
                    p = pts[0].scenePosition()
                    self.taps.append({'kind': 'touch', 'x': round(p.x(), 2), 'y': round(p.y(), 2), 't': time.time()})
            elif t == QEvent.Type.MouseButtonPress:
                p = event.scenePosition()
                self.taps.append({'kind': 'mouse', 'x': round(p.x(), 2), 'y': round(p.y(), 2), 't': time.time()})
        except Exception:
            pass
        return False


class Probe(QObject):
    def __init__(self, app, base_dir, logger):
        super().__init__(app)
        self.app = app
        self.base = base_dir
        self.logger = logger
        self.app_dir = os.getcwd()   # p4a: the extracted app directory (files/app)
        self.cmd_dir = os.path.join(base_dir, 'cmd')
        self.out_dir = os.path.join(base_dir, 'out')
        self.timer = QTimer(self)
        self.timer.setInterval(POLL_MS)
        self.timer.timeout.connect(self.tick)
        self.taps = _TapFilter(self)
        self._filtered = None
        self.version = probe_version()

    def start(self):
        for d in (self.base, self.cmd_dir, self.out_dir):
            os.makedirs(d, mode=0o700, exist_ok=True)
        self.timer.start()

    def window(self):
        for obj in self.app.engine.rootObjects():
            if isinstance(obj, QQuickWindow):
                if self._filtered is not obj:
                    obj.installEventFilter(self.taps)
                    self._filtered = obj
                return obj
        return None

    def secure(self):
        try:
            return bool(self.app.appController.secureWindow)
        except Exception:
            return None

    def tick(self):
        try:
            names = [n for n in os.listdir(self.cmd_dir) if n.endswith('.json') and n[:-5].isdigit()]
        except FileNotFoundError:
            return
        self.window()   # the tap filter is installed as soon as the window exists
        if not names:
            return
        name = min(names, key=lambda n: int(n[:-5]))
        seq = int(name[:-5])
        path = os.path.join(self.cmd_dir, name)
        what = '?'
        try:
            with open(path, encoding='utf-8') as f:
                cmd = json.load(f)
            what = str(cmd.get('cmd'))
            handler = getattr(self, 'cmd_' + what, None)
            if handler is None:
                raise ValueError('unknown command')
            reply = {'seq': seq, 'cmd': what, 'ok': True, 'result': handler(cmd)}
            self.logger.info(f'testkit {seq} {what} ok')
        except Exception as e:
            reply = {'seq': seq, 'cmd': what, 'ok': False, 'error': type(e).__name__}
            self.logger.info(f'testkit {seq} {what} error {type(e).__name__}')
        reply['secure'] = self.secure()
        reply['time'] = time.time()
        tmp = os.path.join(self.out_dir, f'.{seq}.tmp')
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(reply, f)
        os.replace(tmp, os.path.join(self.out_dir, f'{seq}.json'))
        try:
            os.remove(path)
        except FileNotFoundError:
            pass

    # --- commands (read-only) ---
    def cmd_hello(self, cmd):
        w = self.window()
        return {
            'version': self.version,
            'gates': True,
            'pid': os.getpid(),
            'app_dir': self.app_dir,
            'qml_disk_cache_disabled': os.environ.get('QML_DISABLE_DISK_CACHE') == '1',
            'window': None if w is None else {
                'x': w.x(), 'y': w.y(), 'width': w.width(), 'height': w.height(), 'dpr': w.devicePixelRatio()},
        }

    def cmd_tree(self, cmd):
        w = self.window()
        if w is None:
            return {'window': None, 'items': []}
        return {'window': {'x': w.x(), 'y': w.y(), 'width': w.width(), 'height': w.height(),
                           'dpr': w.devicePixelRatio()},
                'items': walk(w)}

    def cmd_taps(self, cmd):
        since = int(cmd.get('since', 0))
        return {'count': len(self.taps.taps), 'taps': self.taps.taps[since:]}

    def cmd_loaded(self, cmd):
        files = {}
        for rel in cmd.get('paths', []):
            full = confined(self.app_dir, rel)
            files[rel] = None if full is None else file_sha256(full)
        modules = {}
        for name in cmd.get('modules', []):
            m = sys.modules.get(name)
            spec = getattr(m, '__spec__', None)
            modules[name] = None if spec is None else {
                'origin': spec.origin, 'loader': type(spec.loader).__name__}
        return {'files': files, 'modules': modules}
