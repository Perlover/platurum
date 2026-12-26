"""BR-733: while the log is collected the window that asked says so, and nothing can be pressed twice.

Both windows, «Share log file» and «Share full log file»: after the consent the button is disabled and reads
«Collecting the log...» with the busy mark, the window stays until the file is ready, then it closes and the system
«Share» opens; a window that is closed earlier leaves nothing shared and nothing in Downloads.

The scene is that of tests/qml/test_qml_full_log.py (the real SettingsTab, the product's QEAppController in a real
engine; its docstring names the stand-ins), with these differences:
- Downloads: the product's own _save_chunks_to_downloads, _save_text_to_downloads and _drop_saved_file run, over a
  stand-in of Android's resolver that keeps the files in a directory (`insert`, `openFileDescriptor`, `update`, `delete`;
  a pending file has a hidden name there, as on Android 14); the copies to share are the product's, in a cache of the scene;
- Java's objects are stand-ins that record when they are let go of: `uri freed`, and `freed too late` for any of them that
  a thread lets go of after it has left Java;
- gates: the work can be held at six places: `collect` (before the end of the log is read), `write` (the file exists in
  Downloads and nothing is written yet), `copy` (it is written, and its copy is not), `written` (the file is whole), `ended` (the thread has done its work and has not
  told the GUI thread yet; the call that leaves Java stands there, and is not made), `told` (it has told it, and has
  not come to its end);
- a record of what happened, in its order, and whether it happened on the GUI thread: `frame` (a picture was shown;
  with it, whether the window said by then that the log is collected), `read` (a log file is opened by the thread of
  a run), `insert`, `write`, `copy` (the file is read back), `publish`, `delete`, `share`.
The expected values are literals of the brief (the words, the order, what is left) typed here.
NOT measured here, only on the device: Android's own resolver and «Share» window, and the way of the back gesture
through main.qml (the cells call what that handler calls, doClose() of the window on top).
"""
import json
import os
import subprocess
import sys
import tempfile
import shutil

from . import test_qml_full_log as fl
from .test_qml_share_log import HEADER, GOLDEN_NODE_A

COLLECTING = 'Collecting the log...'
FULL, ANONYMISED = 'Share full log file', 'Share log file'
CONSENT = {FULL: 'fullLogConsentShare', ANONYMISED: 'shareLogYes'}

_SCENE_AT = '    // the name of a row as the row shows it'
_SCENE_EXTRA = r'''
    LayoutMirroring.enabled: RIGHT_TO_LEFT  // as main.qml
    LayoutMirroring.childrenInherit: true

    function _all(item, name, acc) {
        if (item.objectName === name)
            acc.push(item)
        var kids = item.children || []
        for (var i = 0; i < kids.length; i++)
            _all(kids[i], name, acc)
        return acc
    }
    function _isCollecting() {
        var d = _top()
        return d !== null && d.collecting === true
    }
    // the window on top and its buttons, as they are now: nothing is waited for
    function _now() {
        var d = _top()
        if (!d)
            return { windows: activeDialogs.length }
        var buttons = []
        for (var i = 0; i < d.buttons.length; i++) {
            var b = d.buttons[i]
            if (!b.visible)
                continue
            var texts = _texts(b.contentItem, [])
            var marks = _all(b.contentItem, 'collectingMark', [])
            var label = null
            ;(function walk(it) {
                if (it.lineCount !== undefined && it.truncated !== undefined && it.text !== '' && it.visible) label = it
                for (var k = 0; k < (it.children || []).length; k++) walk(it.children[k])
            })(b.contentItem)
            metrics.font = label.font
            var widest = 0, words = label.text.split(' ')
            for (var w = 0; w < words.length; w++)
                widest = Math.max(widest, metrics.advanceWidth(words[w]))
            buttons.push({ name: b.objectName, text: b.text, enabled: b.enabled, box: _box(b), color: '' + label.color,
                           label: texts[0], painted: [label.contentWidth, label.contentHeight], widestWord: widest,
                           mark: marks.length > 0 && marks[0].visible ? { running: marks[0].running, box: _box(marks[0]) }
                                                                       : null })
        }
        return { windows: activeDialogs.length, name: d.objectName, collecting: d.collecting, box: _box(d.background),
                 window: [app.contentItem.width, app.contentItem.height], buttons: buttons, title: d.title,
                 body: { box: _box(d.contentItem), contentHeight: d.contentItem.contentHeight,
                         interactive: d.contentItem.interactive, line: d._textLine },
                 disabled: '' + Qt.rgba(m3.surfaceOn.r, m3.surfaceOn.g, m3.surfaceOn.b, 0.38) }
    }
    FontMetrics { id: metrics }
    function now() { return JSON.stringify(_now()) }
    function _buttonOnTop(name) {
        var d = _top()
        for (var i = 0; d && i < d.buttons.length; i++)
            if (d.buttons[i].visible && (d.buttons[i].objectName === name || d.buttons[i].text === name))
                return d.buttons[i]
        return null
    }
    function _touch(x, y, wait) {
        var target = app.contentItem
        var s = tc.touchEvent(target); s.press(0, target, x, y); s.commit()
        tc.wait(wait)
        s = tc.touchEvent(target); s.release(0, target, x, y); s.commit()
    }
    // A tap on the button of the consent, once it is enabled; answers how the window was before the tap and how it is
    // the moment the finger has left, before the event loop has run again
    function consent(name) {
        var b = _buttonOnTop(name)
        for (var n = 0; n < 500 && !b.enabled; n++)
            tc.wait(10)
        var before = _now()
        var p = b.mapToItem(null, b.width / 2, b.height / 2)
        _touch(p.x, p.y, 15)
        return JSON.stringify({ before: before, after: _now() })
    }
    // a tap at a place of the screen, whatever is there
    function tapAt(x, y) {
        _touch(x, y, 15)
        tc.wait(60)
        return now()
    }
    function tapNow(name) {
        var b = _buttonOnTop(name)
        var p = b.mapToItem(null, b.width / 2, b.height / 2)
        return tapAt(p.x, p.y)
    }
    function tapCancel() {
        var b = _buttonOnTop('Cancel')
        var p = b.mapToItem(null, b.width / 2, b.height / 2)
        _touch(p.x, p.y, 15)
        tc.wait(300)
        return now()
    }
    // a tap on «Cancel»: how the window is the moment the finger has left, before the event loop has run again
    function cancelNow() {
        var b = _buttonOnTop('Cancel'), d = _top()
        var p = b.mapToItem(null, b.width / 2, b.height / 2)
        _touch(p.x, p.y, 15)
        return JSON.stringify({ visible: d.visible, opened: d.opened })
    }
    // the window is dismissed by a tap on the scrim and, `gap` ms later, a finger taps where the button of the consent is
    function dismissThenConsent(name, gap) {
        var b = _buttonOnTop(name), d = _top()
        var p = b.mapToItem(null, b.width / 2, b.height / 2), box = _box(d.background)
        _touch(box[0] + box[2] / 2, Math.max(2, box[1] / 2), 10)
        tc.wait(gap)
        var out = { visible: d.visible, opened: d.opened, enabled: b.enabled }
        _touch(p.x, p.y, 15)
        tc.wait(450)
        return JSON.stringify(out)
    }
    // the consent, and the app leaves the screen in the same moment: nothing is drawn any more
    function consentAndHide(name) {
        var said = consent(name)
        app.visible = false
        return said
    }
    // the window of a row at rest and, accepted (by the bare signal its button emits), while the log is collected; with
    // `cancel` as the word of the button that cancels, if it is given
    function layout(headline, cancel) {
        var row = _find(tab, headline)
        _reveal(row)
        row.clicked()
        for (var i = 0; i < 500 && !_top(); i++)
            tc.wait(5)
        if (cancel !== '') {
            _top().cancelText = cancel
            var button = _buttonOnTop('fullLogConsentCancel')
            if (button)
                button.text = cancel
        }
        tc.wait(30)
        var rest = _now()
        _top().accepted()
        tc.wait(60)
        var busy = _now()
        _top().doClose()
        for (var n = 0; n < 500 && _top(); n++)
            tc.wait(5)
        tc.wait(250)
        return JSON.stringify({ rest: rest, busy: busy })
    }

'''

_SAVES_AT = '''qeapp._save_chunks_to_downloads = save
qeapp._save_text_to_downloads = save_text
qeapp._share_file = lambda file, title: shared.append({'copy': file.copy, 'title': title})
'''
_SAVES = r'''
import tempfile
events = []  # what happened, in its order: [what, on the GUI thread?, more]
gates = {name: threading.Event() for name in ('collect', 'write', 'copy', 'written', 'ended', 'told')}
for gate in gates.values():
    gate.set()
downloads = tempfile.mkdtemp(dir=args['path'])
cache = tempfile.mkdtemp(dir=args['path'])
files = {}  # uri -> path
names = {}  # uri -> the name it gets when it is whole
fail_write, fail_copy = [], []


def happened(what, more=None):
    events.append([what, threading.current_thread() is threading.main_thread(), more])


def reached(name):
    happened('at ' + name)
    gates[name].wait(60)


class JavaObject:
    """Says when it is let go of by a thread that has left Java already: pyjnius would attach that thread again."""

    def __del__(self):
        thread = threading.current_thread()
        if getattr(thread, 'left_java', False):
            happened('freed too late', type(self).__name__)
        elif isinstance(self, Uri):
            happened('uri freed', self.text)


class Uri(JavaObject):
    def __init__(self, text):
        self.text = text

    def toString(self):
        return self.text


class Integer(JavaObject):
    def __init__(self, value):
        self.value = value


class Values(JavaObject):
    def __init__(self):
        self.values = {}

    def put(self, name, value):
        assert isinstance(value, (str, Integer)), 'pyjnius: No methods called put matching your arguments'
        self.values[name] = value


class Descriptor(JavaObject):
    def __init__(self, path, mode):
        self.path, self.mode = path, mode

    def detachFd(self):
        return os.open(self.path, {'w': os.O_WRONLY, 'r': os.O_RDONLY}[self.mode])


class Resolver(JavaObject):
    def insert(self, base, values):
        assert base == 'content://media/external/downloads' and values.values['mime_type'] == 'text/plain'
        assert values.values['is_pending'].value == 1
        uri = f'{base}/{len(events)}'
        names[uri] = values.values['_display_name']
        files[uri] = os.path.join(downloads, f'.pending-{len(events)}-{names[uri]}')
        open(files[uri], 'x').close()
        happened('insert', uri)
        return Uri(uri)

    def openFileDescriptor(self, uri, mode):
        place, fails = {'w': ('write', fail_write), 'r': ('copy', fail_copy)}[mode]
        reached(place)
        happened(place, uri.text)
        if fails:
            raise OSError('no room')
        return Descriptor(files[uri.text], mode)

    def update(self, uri, values, where, args):
        assert (list(values.values), values.values['is_pending'].value, where, args) == (['is_pending'], 0, None, None)
        stem, ext = os.path.splitext(names[uri.text])
        path, n = os.path.join(downloads, stem + ext), 0
        while os.path.exists(path):  # as Android names a second file of one name
            n += 1
            path = os.path.join(downloads, f'{stem} ({n}){ext}')
        os.rename(files[uri.text], path)
        files[uri.text] = path
        happened('publish', uri.text)
        return 1

    def delete(self, uri, where, args):
        assert where in (None, 'is_pending=1') and args is None
        os.remove(files.pop(uri.text))
        happened('delete', uri.text)
        return 1


class Directory(JavaObject):
    def getAbsolutePath(self):
        return cache


class Activity:
    def getContentResolver(self):
        return Resolver()

    def getCacheDir(self):
        return Directory()


class MediaDownloads:
    EXTERNAL_CONTENT_URI = 'content://media/external/downloads'


before_the_thread = qeapp.what_identifies_us_in_logs, qeapp.log_sharing_key
qeapp.autoclass = {'android.provider.MediaStore$Downloads': MediaDownloads,
                   'android.content.ContentValues': Values, 'java.lang.Integer': Integer,
                   'android.net.Uri': type('Uris', (), {'parse': staticmethod(Uri)})}.__getitem__
qeapp.jpythonActivity = Activity()
if args.get('killed'):  # an earlier process died over this file
    values = Values()
    for name, value in (('_display_name', 'platurum-full-log-1.txt'), ('mime_type', 'text/plain'), ('is_pending', Integer(1))):
        values.put(name, value)
    qeapp._note_unfinished(Resolver().insert('content://media/external/downloads', values).text)
    assert len(os.listdir(downloads)) == len(os.listdir(os.path.join(cache, 'shared', 'unfinished'))) == 1
save_chunks = qeapp._save_chunks_to_downloads


def gated_save_chunks(filename, chunks, each=iter):
    saved = save_chunks(filename, chunks, each)
    reached('written')
    return saved


qeapp._save_chunks_to_downloads = gated_save_chunks


def leave_java():  # (the last thing a thread does before it tells the GUI)
    reached('ended')
    threading.current_thread().left_java = True


qeapp._detach_thread_from_java = leave_java


def share_file(saved, title):
    happened('share')
    assert saved.copy.startswith(cache + '/shared/copies/')
    with open(saved.copy, encoding='utf-8') as f:
        shared.append({'name': os.path.basename(saved.copy), 'title': title, 'text': f.read()})


qeapp._share_file = share_file


def audit_reads(event, a):
    if event == 'open' and threading.current_thread().name == 'log-file' and isinstance(a[0], (str, bytes, os.PathLike)) \
            and os.fsdecode(a[0]).startswith(logs):
        happened('read')


sys.addaudithook(audit_reads)

# the log of the first messages, which keeps their exceptions, is gone once the app has started (configure_logging)
from electrum import logging as electrum_logging
import logging
logging.getLogger().removeHandler(electrum_logging._inmemory_startup_logs)
electrum_logging._inmemory_startup_logs = None

no_threads = []  # not empty: the system gives no new thread
start_thread = threading.Thread.start


def start(thread):
    if no_threads and thread.name == 'log-file':
        raise RuntimeError("can't start new thread")
    start_thread(thread)


threading.Thread.start = start
'''
_READ_AT = '''qeapp.read_recent_logs = read_recent_logs
'''
_READ = '''

def gated_read_recent_logs(*a, **kw):
    reached('collect')
    return read_recent_logs(*a, **kw)


qeapp.read_recent_logs = gated_read_recent_logs
'''
_CONTEXT_AT = "ctx.setContextProperty('SCENE_WIDTH', args.get('width', 360))\n"
_CONTEXT = "ctx.setContextProperty('RIGHT_TO_LEFT', args.get('rtl', False))\n"
_FRAMES_AT = '''former = []  # consent windows'''
_FRAMES = '''class Telling:  # the signal by which a thread tells the GUI thread, and what comes after it
    def __init__(self, signal):
        self.signal = signal

    def emit(self):
        self.signal.emit()
        reached('told')


controller._fullLogReady = Telling(controller._fullLogReady)
w.frameSwapped.connect(lambda: happened('frame', bool(w._isCollecting())))
'''
_STEP_AT = "    raise SystemExit('unknown step ' + op)\n"
_STEP = r'''
    if op == 'gate':        # holds the work at this place (True) or lets it go on (False)
        gates[arg[0]].clear() if arg[1] else gates[arg[0]].set()
        return None
    if op == 'cancel_and_let_go':  # «Cancel», and the held work goes on while the window is only closing
        window = json.loads(w.cancelNow())
        gates[arg].set()
        return window
    if op == 'no_gc':       # what a cycle of references holds stays: nothing else will let go of it
        import gc
        return gc.disable()
    if op == 'until':       # until the work has come to this place since the last 'forget'
        t0 = time.monotonic()
        while not any(e[0] == arg for e in events) and time.monotonic() - t0 < 30:
            settle(0.02)
        return any(e[0] == arg for e in events)
    if op == 'forget':
        del events[:], shared[:], plain[:], toasts[:]
        return None
    if op == 'events':
        return list(events)
    if op == 'downloads':   # the files there: name -> text
        return {name: open(os.path.join(downloads, name), encoding='utf-8').read() for name in os.listdir(downloads)}
    if op == 'private':     # what is left in the app's own storage: the names of the copies, how many notes
        shared_files = os.path.join(cache, 'shared')
        here = {d: [f for _, _, found in os.walk(os.path.join(shared_files, d)) for f in found]
                for d in ('copies', 'unfinished')}
        return [sorted(here['copies']), len(here['unfinished'])]
    if op == 'fail_copy':
        fail_copy[:] = [1] if arg else []
        return None
    if op == 'idle':        # until no thread of a run is left and the GUI thread has heard of all
        t0 = time.monotonic()
        while (any(t.name == 'log-file' for t in threading.enumerate()) or controller._ended_log_runs
               or json.loads(w.now())['windows']) and time.monotonic() - t0 < 30:
            settle(0.05)
        settle(0.1)
        return time.monotonic() - t0 < 30
    if op == 'fail_write':
        fail_write[:] = [1] if arg else []
        return None
    if op == 'show':
        w.setVisible(True)
        return settle(0.1)
    if op == 'broken':      # what the anonymised log needs before its thread starts: this function of qeapp fails (or None)
        qeapp.what_identifies_us_in_logs, qeapp.log_sharing_key = before_the_thread

        def breaks(*a):
            raise RuntimeError('canary boom')
        if arg:
            setattr(qeapp, arg, breaks)
        return None
    if op == 'no_threads':
        no_threads[:] = [1] if arg else []
        return None
    if op == 'size':        # the width of the window and the text size in percent
        w.setWidth(arg[0])
        config.m3TextScale = arg[1]
        return settle(0.15)
    if op == 'grab':        # a picture of the window
        w.grabWindow().save(arg)
        return None
    if op == 'theme':
        config.m3Theme = arg
        return settle(0.1)
    if op == 'mark':        # how much of the box of the busy mark is painted: the part that is not the window's colour
        (box,) = [b['mark']['box'] for b in json.loads(w.now())['buttons'] if b['mark']]
        picture = w.grabWindow()
        ratio = picture.width() / w.width()
        x, y, width, height = (round(v * ratio) for v in box)
        ground = picture.pixelColor(x, y).name()
        painted = sum(picture.pixelColor(x + i, y + j).name() != ground for i in range(width) for j in range(height))
        return [ground, painted / (width * height)]
'''


def _one(text, at, new, before=False):
    assert text.count(at) == 1, 'the scene of test_qml_full_log moved: ' + at
    return text.replace(at, new + at if before else at + new)


SCENE = _one(fl._SCENE, _SCENE_AT, _SCENE_EXTRA, before=True)
DRIVER = fl._DRIVER.replace(_SAVES_AT, _SAVES)
assert DRIVER != fl._DRIVER
DRIVER = _one(DRIVER, _READ_AT, _READ)
DRIVER = _one(DRIVER, _CONTEXT_AT, _CONTEXT)
DRIVER = _one(DRIVER, _FRAMES_AT, _FRAMES, before=True)
DRIVER = _one(DRIVER, _STEP_AT, _STEP, before=True)


class Scenes(fl._Scenes):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        icons = os.path.join(fl.ROOT, 'electrum', 'gui', 'icons')
        for name in os.listdir(icons):
            if name.startswith('platurum_knot'):  # the busy mark
                shutil.copy(os.path.join(icons, name), os.path.join(cls.tmp, 'electrum', 'gui', 'icons'))
        with open(os.path.join(cls.m3, 'main.qml'), 'w', encoding='utf-8') as f:
            f.write(SCENE)

    def play(self, steps, **args):
        """fl._Scenes.play with this file's driver, the switch of the log file on"""
        path = tempfile.mkdtemp(prefix='share-busy-data-')
        self.addCleanup(shutil.rmtree, path)
        fl._write_logs(path)
        args = dict(args, steps=[['switch', True], ['forget', None], *steps], path=path)
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
        proc = subprocess.run([sys.executable, '-c', DRIVER, self.m3, json.dumps(args), fl.ROOT],
                              capture_output=True, text=True, env=env, timeout=240)
        lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
        if not lines:
            raise AssertionError(f'scene failed (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-4000:]}')
        out = json.loads(lines[-1][5:])
        if 'error' in out:
            raise AssertionError('scene did not load: %r' % out['error'])
        return out['results'][2:]


def tap(row):
    return ['q', ['tapRow', row]]


def consent(row):
    return ['q', ['consent', CONSENT[row]]]


NOW = ['q', ['now']]
SHARED = [['shared', None], ['downloads', None], ['counts', None], ['events', None]]
WAYS = {'the button': ['q', ['tapCancel']], 'a tap outside': ['q', ['tapOutside']], 'the back button': ['q', ['back']],
        'escape': ['q', ['key', 'escape']]}


def the_button(window, row):
    return next(b for b in window['buttons'] if b['name'] == CONSENT[row])


class TestTheWindowSaysThatTheLogIsCollected(Scenes):
    """Acceptance 1 and 2."""

    def test_the_button_is_disabled_at_once_and_the_window_stays_until_the_file_is_ready(self):
        for row, name, first in ((FULL, 'platurum-full-log', HEADER), (ANONYMISED, 'platurum-log', '20261115T101500')):
            with self.subTest(row=row):
                _, _, tapped, reached, held, taps_1, taps_2, taps_3, events, _, idle, after, shared, files, counts, _ = \
                    self.play([
                        ['gate', ['collect', True]], tap(row), consent(row), ['until', 'at collect'], NOW,
                        ['q', ['tapNow', CONSENT[row]]], ['q', ['tapNow', CONSENT[row]]],
                        ['q', ['tapNow', CONSENT[row]]], ['events', None], ['gate', ['collect', False]],
                        ['idle', None], NOW, *SHARED])
                before, at_once = the_button(tapped['before'], row), the_button(tapped['after'], row)
                self.assertEqual((before['enabled'], before['text'], before['mark']),
                                 (True, 'Yes' if row == ANONYMISED else row, None))
                self.assertTrue(reached)
                for window in (tapped['after'], held):  # the moment the finger left; while the log is collected
                    button = the_button(window, row)
                    self.assertEqual((window['windows'], window['collecting']), (1, True))
                    self.assertEqual((button['enabled'], button['text'], button['color']),
                                     (False, COLLECTING, window['disabled']))
                    self.assertEqual(button['mark']['running'], True)
                self.assertNotEqual(before['color'], at_once['color'])
                # three more taps: the same window, the one run
                for window in (taps_1, taps_2, taps_3):
                    self.assertEqual((window['windows'], [b['text'] for b in window['buttons'] if b['name'] == CONSENT[row]]),
                                     (1, [COLLECTING]))
                self.assertEqual([e[0] for e in events].count('at collect'), 1)
                # the file is ready: the window is gone, one file, one «Share»
                self.assertTrue(idle)
                self.assertEqual(after, {'windows': 0})
                self.assertEqual((len(shared), len(files), counts['busy']), (1, 1, False))
                (filename, text), = files.items()
                self.assertRegex(filename, '^' + name + r'-\d{8}-\d{6}\.txt$')
                self.assertTrue(text.startswith(first), text[:80])
                self.assertEqual(GOLDEN_NODE_A in text, row == FULL)
                self.assertEqual((shared[0]['name'], shared[0]['text']), (filename, text))  # (whole when it was shared)
                self.assertEqual(counts['toasts'], ['Saved to Downloads: ' + filename])

    def test_the_person_sees_it_before_any_log_is_read_and_the_gui_thread_does_none_of_the_work(self):
        for row in (FULL, ANONYMISED):
            with self.subTest(row=row):
                events = self.play([tap(row), ['forget', None], consent(row), ['idle', None], ['events', None]])[-1]
                order = [e[0] for e in events]
                before_the_read = events[:order.index('read')]
                # a picture with the window saying so was shown, and only then the first log file was opened
                self.assertIn(['frame', True, True], before_the_read)
                self.assertEqual([e[0] for e in before_the_read if e[0] not in ('frame', 'at collect')], [])
                on_gui_thread = {what: {e[1] for e in events if e[0] == what}
                                 for what in ('read', 'insert', 'write', 'share')}
                self.assertEqual(on_gui_thread, {'read': {False}, 'insert': {False}, 'write': {False}, 'share': {True}})
                self.assertEqual([x for x in order if x in ('insert', 'write', 'delete', 'share')],
                                 ['insert', 'write', 'share'])


    def test_the_work_starts_also_when_nothing_is_drawn_after_the_consent(self):
        # (the app has left the screen in the same moment: no picture will tell that the person has seen the window)
        for row in (FULL, ANONYMISED):
            with self.subTest(row=row):
                r = self.play([['gate', ['collect', True]], tap(row), ['forget', None],
                               ['q', ['consentAndHide', CONSENT[row]]], ['until', 'at collect'], ['events', None],
                               ['show', None], ['gate', ['collect', False]], ['idle', None], *SHARED])
                self.assertEqual(r[3]['after']['collecting'], True)
                self.assertEqual(r[4], True)
                # not the pictures started it: that takes two, and at most one was shown before the app left the screen
                self.assertLess(len([e for e in r[5] if e[0] == 'frame' and e[2]]), 2)
                self.assertEqual((r[8], len(r[9]), len(r[10])), (True, 1, 1))

    def test_the_busy_mark_is_painted_in_both_themes(self):
        # (the band that travels along it is drawn by a shader, which the offscreen platform has not: not measured)
        for row in (FULL, ANONYMISED):
            with self.subTest(row=row):
                r = self.play([['gate', ['collect', True]], ['theme', 'light'], tap(row), consent(row),
                               ['until', 'at collect'], ['settle', 0.2], ['mark', None], ['theme', 'dark'],
                               ['settle', 0.2], ['mark', None]])
                (light, part), (dark, part_in_dark) = r[6], r[9]
                self.assertGreater(int(light[1:3], 16), 0xc0)  # the ground of the window: light, then dark
                self.assertLess(int(dark[1:3], 16), 0x40)
                # the strands of the knot take a good part of its box, and not all of it
                for share in (part, part_in_dark):
                    self.assertGreater(share, 0.15)
                    self.assertLess(share, 0.9)


class TestAWindowClosedEarlierLeavesNothing(Scenes):
    """Acceptance 4: whatever closes the window, wherever the work is."""

    # where the work is held -> what is left to undo in Downloads by the time it goes on
    PLACES = {'collect': [], 'write': ['insert', 'write', 'delete'], 'copy': ['insert', 'write', 'delete'],
              'written': ['insert', 'write', 'delete'],
              'ended': ['insert', 'write', 'delete']}

    def _cancelled(self, row):
        steps, n = [], 0
        for place in self.PLACES:
            for way in WAYS.values():
                part = [['forget', None], ['gate', [place, True]], tap(row), consent(row), ['until', 'at ' + place], way,
                        NOW, ['counts', None], ['gate', [place, False]], ['idle', None], ['private', None], *SHARED]
                n = len(part)
                steps += part
        # ... and then, in the same process, a run that is not cancelled: the row works
        results = self.play(steps + [['forget', None], tap(row), consent(row), ['idle', None], *SHARED])
        for i, (place, way) in enumerate((place, way) for place in self.PLACES for way in WAYS):
            with self.subTest(place=place, way=way):
                r = results[i * n:(i + 1) * n]
                self.assertEqual(r[3]['after']['collecting'], True)
                self.assertTrue(r[4])
                self.assertEqual(r[6], {'windows': 0})  # closed while the work was still held
                self.assertEqual((r[7]['busy'], r[7]['consent']), (False, False))
                self.assertTrue(r[9])
                self.assertEqual(r[10], [[], 0])  # BR-767: no copy either, wherever the work was
                shared, files, counts, events = r[11:15]
                self.assertEqual((shared, files, counts['toasts'], counts['plain']), ([], {}, [], 0))
                self.assertEqual([e[0] for e in events if e[0] in ('insert', 'write', 'delete', 'share')],
                                 self.PLACES[place])
                self.assertEqual({e[1] for e in events if e[0] == 'delete'} - {False}, set())  # not by the GUI thread
                # no other app saw it, unless it was whole before the person cancelled
                self.assertEqual([e[0] for e in events if e[0] == 'publish'], ['publish'] * (place in ('written', 'ended')))
                # the thread that made the file deletes it, before it ends and the next run begins; only when it
                # had done its work already, another does
                order = [e[0] for e in events if e[0] in ('delete', 'at ended')]
                self.assertEqual(order, {'collect': ['at ended'], 'write': ['delete', 'at ended'],
                                         'copy': ['delete', 'at ended'],
                                         'written': ['delete', 'at ended'],
                                         'ended': ['at ended', 'delete', 'at ended']}[place])
        shared, files, counts, _ = results[-4:]
        self.assertEqual((len(shared), len(files), len(counts['toasts'])), (1, 1, 1))

    def test_the_full_log(self):
        self._cancelled(FULL)

    def test_the_anonymised_log(self):
        self._cancelled(ANONYMISED)

    def test_no_thread_lets_go_of_a_java_object_after_it_has_left_java(self):
        """pyjnius attaches a thread to Java to let go of an object of its, whatever the thread has done before, and a
        thread that ends attached aborts the app. The thread of a run is held after it has told the GUI thread, until that
        one has done with the file: so the thread is the last to hold the run."""
        for row in (FULL, ANONYMISED):
            for outcome, (steps, happens) in {
                    'shared': ([['until', 'share'], ['settle', 0.5]], ['insert', 'share']),
                    'not saved': ([['until', 'at told'], ['settle', 0.5]], ['insert', 'delete']),
                    'no copy': ([['until', 'at told'], ['settle', 0.5]], ['insert']),
                    'closed late': ([['until', 'at ended'], WAYS['the button'], ['gate', ['ended', False]],
                                     ['until', 'delete'], ['settle', 0.5]], ['insert', 'delete'])}.items():
                with self.subTest(row=row, outcome=outcome):
                    events = self.play([['no_gc', None], ['fail_write', outcome == 'not saved'],
                                        ['fail_copy', outcome == 'no copy'], ['gate', ['ended', outcome == 'closed late']],
                                        ['gate', ['told', True]], tap(row), consent(row), *steps,
                                        ['gate', ['told', False]], ['idle', None], ['events', None]])[-1]
                    self.assertEqual([e[2] for e in events if e[0] == 'freed too late'], [])
                    self.assertEqual([e[0] for e in events if e[0] in ('insert', 'delete', 'share')], happens)
                    (uri,) = [e[2] for e in events if e[0] == 'insert']
                    # let go of, once, and without the garbage collector (its thread can be any); after «Share» by the
                    # GUI thread
                    freed = [e[1:] for e in events if e[0] == 'uri freed']
                    self.assertEqual([more for _, more in freed], [uri])
                    if outcome == 'shared':
                        self.assertEqual(freed[0][0], True)

    def test_a_file_that_is_ready_while_the_window_is_closing_is_not_shared(self):
        """The person has cancelled when the window starts to close, not when it has gone."""
        for row in (FULL, ANONYMISED):
            for place in self.PLACES:
                with self.subTest(row=row, place=place):
                    r = self.play([['gate', [place, True]], tap(row), consent(row), ['until', 'at ' + place],
                                   ['cancel_and_let_go', place], ['idle', None], *SHARED])
                    self.assertEqual(r[4], {'visible': True, 'opened': False})  # still on the screen, closing
                    self.assertTrue(r[5])
                    shared, files, counts, events = r[6:]
                    self.assertEqual((shared, files, counts['toasts'], counts['plain']), ([], {}, [], 0))
                    self.assertEqual([e for e in events if e[0] == 'share'], [])

    def test_without_a_thread_for_it_the_file_of_a_late_cancel_is_deleted_all_the_same(self):
        for row in (FULL, ANONYMISED):
            with self.subTest(row=row):
                *_, private, shared, files, counts, events = self.play([
                    ['gate', ['ended', True]], tap(row), consent(row), ['until', 'at ended'], WAYS['the button'],
                    ['no_threads', True], ['gate', ['ended', False]], ['idle', None], ['private', None], *SHARED])
                self.assertEqual(private, [[], 0])
                self.assertEqual((shared, files, counts['toasts']), ([], {}, []))
                self.assertEqual([e[:2] for e in events if e[0] in ('insert', 'delete')],
                                 [['insert', False], ['delete', True]])  # by the GUI thread: there is no other
                self.assertEqual([e for e in events if e[0] == 'freed too late'], [])

    def test_a_new_consent_waits_for_the_dropped_work_and_gives_the_one_file(self):
        for dropped, asked in ((FULL, FULL), (ANONYMISED, ANONYMISED), (FULL, ANONYMISED), (ANONYMISED, FULL)):
            with self.subTest(dropped=dropped, asked=asked):
                r = self.play([
                    ['gate', ['write', True]], tap(dropped), consent(dropped), ['until', 'at write'], WAYS['the button'],
                    tap(asked), consent(asked), ['settle', 0.7], NOW, ['events', None], ['gate', ['write', False]],
                    ['idle', None], *SHARED])
                window, while_held, shared, files, counts, events = r[8], r[9], *r[12:]
                # the second window waits, and says the same; its log is not read while the dropped work is there
                self.assertEqual((window['windows'], the_button(window, asked)['text']), (1, COLLECTING))
                self.assertEqual([e[0] for e in while_held].count('at collect'), 1)
                self.assertEqual([e[0] for e in while_held if e[0] in ('insert', 'share')], ['insert'])
                # then the dropped file goes first, and the one that was asked for is made and shared
                happened = [e for e in events if e[0] in ('insert', 'delete', 'share')]
                self.assertEqual([e[0] for e in happened], ['insert', 'delete', 'insert', 'share'])
                self.assertEqual(happened[0][2], happened[1][2])
                self.assertEqual((len(shared), len(files), len(counts['toasts'])), (1, 1, 1))
                self.assertEqual([(s['name'], s['text']) for s in shared], list(files.items()))  # a copy of that file
                self.assertRegex(list(files)[0], r'^platurum-full-log-' if asked == FULL else r'^platurum-log-')

    def test_a_tap_on_yes_of_a_window_that_is_being_closed_is_no_consent(self):
        for gap in (0, 40, 120):
            with self.subTest(gap=gap):
                _, tapped, idle, shared, files, counts, events = self.play([
                    tap(ANONYMISED), ['q', ['dismissThenConsent', CONSENT[ANONYMISED], gap]], ['idle', None], *SHARED])
                self.assertEqual((tapped['visible'], tapped['opened'], tapped['enabled']), (True, False, False))
                self.assertTrue(idle)
                self.assertEqual((shared, files, counts['toasts']), ([], {}, []))
                self.assertEqual([e for e in events if e[0] == 'read'], [])


class TestNoFileToShare(Scenes):
    """Acceptance 5: the window closes, the message says why, nothing is left, the row works again."""

    def test_the_message_and_the_next_run(self):
        ways = {"Could not collect the log: RuntimeError('canary boom')": (['reading', 'error'], ['reading', None]),
                'The log is empty': (['reading', 'empty'], ['reading', None]),
                "Could not save the log: OSError('no room')": (['fail_write', True], ['fail_write', False])}
        for row in (FULL, ANONYMISED):
            for message, (breaks, mends) in ways.items():
                with self.subTest(row=row, message=message):
                    r = self.play([breaks, tap(row), consent(row), ['idle', None], NOW, *SHARED, mends, ['forget', None],
                                   tap(row), consent(row), ['idle', None], *SHARED])
                    self.assertEqual(r[2]['after']['collecting'], True)
                    self.assertEqual((r[3], r[4]), (True, {'windows': 0}))
                    shared, files, counts, _ = r[5:9]
                    self.assertEqual((shared, files, counts['toasts'], counts['busy']), ([], {}, [message], False))
                    self.assertEqual((len(r[-4]), len(r[-3])), (1, 1))


    def test_a_copy_that_cannot_be_made_keeps_the_file_and_opens_no_share(self):
        """BR-767: the file in Downloads itself is never handed over, the app that got it could delete it"""
        for row, name in ((FULL, 'platurum-full-log'), (ANONYMISED, 'platurum-log')):
            with self.subTest(row=row):
                r = self.play([['fail_copy', True], tap(row), consent(row), ['idle', None], NOW, ['private', None],
                               *SHARED, ['fail_copy', False], ['forget', None], tap(row), consent(row), ['idle', None],
                               *SHARED])
                self.assertEqual((r[3], r[4], r[5]), (True, {'windows': 0}, [[], 0]))
                shared, files, counts, _ = r[6:10]
                (filename, text), = files.items()
                self.assertRegex(filename, '^' + name + r'-\d{8}-\d{6}\.txt$')
                self.assertEqual(GOLDEN_NODE_A in text, row == FULL)
                self.assertEqual((shared, counts['toasts'], counts['busy']), ([], ['Saved to Downloads: ' + filename], False))
                self.assertEqual(len(r[-4]), 1)  # and the next one is shared

    def test_an_anonymised_log_that_fails_before_its_thread_starts(self):
        for function in ('what_identifies_us_in_logs', 'log_sharing_key'):
            with self.subTest(function=function):
                r = self.play([['broken', function], tap(ANONYMISED), consent(ANONYMISED), ['settle', 0.5], NOW, *SHARED,
                               ['broken', None], ['forget', None], tap(ANONYMISED), consent(ANONYMISED), ['idle', None],
                               *SHARED])
                self.assertEqual(r[2]['before']['windows'], 1)
                self.assertEqual(r[4], {'windows': 0})
                shared, files, counts, events = r[5:9]
                self.assertEqual((shared, files, counts['toasts'], counts['busy']),
                                 ([], {}, ['Could not collect the log'], False))
                self.assertEqual([e for e in events if e[0] == 'read'], [])
                self.assertEqual((len(r[-4]), len(r[-3])), (1, 1))

    def test_a_system_that_gives_no_thread_does_not_leave_the_window_waiting(self):
        for row in (FULL, ANONYMISED):
            with self.subTest(row=row):
                r = self.play([['no_threads', True], tap(row), consent(row), ['idle', None], NOW, *SHARED,
                               ['no_threads', False], ['forget', None], tap(row), consent(row), ['idle', None], *SHARED])
                self.assertEqual(r[2]['after']['collecting'], True)
                self.assertEqual((r[3], r[4]), (True, {'windows': 0}))
                shared, files, counts, _ = r[5:9]
                self.assertEqual((shared, files, counts['toasts'], counts['busy']),
                                 ([], {}, ['Could not collect the log'], False))
                self.assertEqual((len(r[-4]), len(r[-3])), (1, 1))


class TestTheStart(Scenes):

    def test_the_app_that_starts_removes_what_a_killed_one_left(self):
        """BR-743: by the controller's own start; the cells of test_qml_share_copy.py call the cleanup themselves"""
        private, files = self.play([['private', None], ['downloads', None]], killed=True)
        self.assertEqual((private, files), ([[], 0], {}))


class TestBelowAndroid10(Scenes):
    """There the end of the log goes to the system sheet as text: the same window, the same cancel."""

    def test_the_text_is_shared_when_the_window_has_waited_for_it_and_not_when_it_was_closed(self):
        for row, title in ((FULL, FULL), (ANONYMISED, 'Platurum log')):
            with self.subTest(row=row):
                _, *r = self.play([
                               ['sdk', 28], ['gate', ['collect', True]], tap(row), consent(row), ['until', 'at collect'],
                               NOW, WAYS['the button'], ['gate', ['collect', False]], ['idle', None], ['plain', None],
                               tap(row), consent(row), ['idle', None], ['plain', None], *SHARED])
                self.assertEqual(the_button(r[4], row)['text'], COLLECTING)
                self.assertEqual(r[8], [])
                (plain,), (shared, files, counts, _) = r[12], r[13:]
                self.assertEqual(plain['title'], title)
                self.assertIn('error reported by ' + (GOLDEN_NODE_A if row == FULL else '<node '), plain['text'])
                self.assertEqual((shared, files, counts['toasts']), ([], {}, []))
