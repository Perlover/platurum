"""BR-755: a window of QML outlives what Python made for it, the garbage collector comes in between, and the window goes.

PyQt keeps a function that is connected to a signal of an object alive itself, and shows it to the collector as held by the
Python side of that object. When the function led back to the window, the three were garbage while the window was still there
in Qt: the collector emptied the function, the window called it as it was destroyed, and the process died (signal 11).

Every scenario runs in a process of its own: the cell reads its exit code (0; a crash is -11) and what it printed at its
end. The collector is off and comes where the scenario says. It empties what it has found in the order of its lists, and that
order says whether a function is emptied while Qt still has it: so it also comes earlier, when it brings about the order that
made the former code crash.
Not every cell is red on that code: a window destroyed while its log is still being collected (the controller holds the run)
and a window of a withdrawal that goes before its page say what the code did and must go on doing. The window of the full log
deleted from Python on its way out ended the process in another way: an exception in a slot.

- TestTheWindowsOfTheLogs: «Share log file» (ShareLogDialog.qml) and «Share full log file» (FullLogConsentDialog.qml), the
  scene and the driver of tests/qml/test_qml_share_busy.py: the product's QEAppController, the real windows, the real
  thread, Android's resolver a stand-in. The way out of the window takes long here (`watch`), as on a phone where the
  person is in the app that got the file: the window is still there when the run is over.
- TestTheWindowOfAWithdrawal: LnurlWithdrawDialog.qml over the scene of tests/qml/test_withdraw_wait.py, its RequestDetails
  made by QML inside a page, as PaymentFlow.qml makes it, and destroyed with the page.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from . import test_qml_full_log as fl
from . import test_qml_share_busy as sb
from . import test_withdraw_wait as ww
from .test_qml_share_busy import FULL, ANONYMISED, CONSENT, NOW, _one, consent, tap

_SCENE = _one(sb.SCENE, sb._SCENE_AT, r'''
    // the window on top, watched without a hand on it (null once it is destroyed); its way out takes long
    property QtObject watched: null
    Transition { id: longExit; PauseAnimation { duration: 2000 } }
    function watch() {
        watched = _top()
        watched.exit = longExit
        return now()
    }
    function there() { return JSON.stringify(watched !== null) }
    function closeIt() {
        watched.doClose()
        return JSON.stringify(watched.visible && !watched.opened)
    }
    function accept() {
        _top().accepted()
        return now()
    }
    // the consent, and the window is closed before the event loop has run again: nothing has been drawn
    function consentAndClose(name) {
        consent(name)
        watch()
        return closeIt()
    }
    // the window of the other row beside the one that is on its way out
    function openRow(headline) {
        _find(tab, headline).clicked()
        for (var i = 0; i < 500 && !_top(); i++)
            tc.wait(5)
        return now()
    }

''', before=True)

_DRIVER = _one(sb.DRIVER, sb._FRAMES_AT, r'''
import gc
gc.disable()
heard = []  # the calls of the handler of a window: was its run the one that is waited for
garbage = set()  # the types of what only the collector could free
cancel_log_run, when_drawn = qeapp.QEAppController._cancel_log_run, qeapp.QEAppController._when_drawn
consent_closed = qeapp.QEAppController._on_full_log_consent_closed


def collector():
    gc.set_debug(gc.DEBUG_SAVEALL)  # found, not freed
    gc.collect()
    gc.set_debug(0)
    garbage.update(type(x).__name__ for x in gc.garbage)
    gc.garbage.clear()
    gc.collect()


def collect_the_young():
    gc.collect(0)


def consent_closed_and_collect(self):
    # the window of the full log is the controller's until here, and Qt's alone from here to its end
    consent_closed(self)
    collector()


def cancel_and_say(self, run):
    heard.append(self._log_run is run)
    cancel_log_run(self, run)


def when_drawn_and_say(self, callback):
    def call():
        if args['at_work']:
            collect_the_young()
        callback()
        happened('work')
    when_drawn(self, call)


qeapp.QEAppController._cancel_log_run = cancel_and_say
qeapp.QEAppController._when_drawn = when_drawn_and_say
qeapp.QEAppController._on_full_log_consent_closed = consent_closed_and_collect
''', before=True)
_DRIVER = _one(_DRIVER, sb._STEP_AT, r'''
    if op == 'gc':
        return collector()
    if op == 'young':
        return collect_the_young()
    if op == 'garbage':
        return sorted(garbage)
    if op == 'gone':        # until the watched window is destroyed
        t0 = time.monotonic()
        while json.loads(w.there()) and time.monotonic() - t0 < 30:
            settle(0.05)
        settle(0.1)
        return not json.loads(w.there())
    if op == 'kill':        # the watched window is destroyed as it is: nothing closes it
        sip.delete(w.property('watched'))
        return settle(0.1)
    if op == 'heard':       # (later calls that find the run over say nothing new)
        return heard[:1] + [x for x in heard[1:] if x]
''', before=True)

HELD = ['until', 'at collect']
WATCH, THERE, CLOSE = ['q', ['watch']], ['q', ['there']], ['q', ['closeIt']]
YOUNG, GC, IDLE, GONE, HEARD, KILL = ([op, None] for op in ('young', 'gc', 'idle', 'gone', 'heard', 'kill'))


def begun(row, held='collect'):
    """a run held at this place, its window watched"""
    return [['gate', [held, True]], tap(row), YOUNG, consent(row), ['until', 'at ' + held], WATCH]


def collected(row):
    """The collector comes after the run is over and before the window is destroyed. The window of the full log is the
    controller's until it has closed: the driver collects right after that (consent_closed_and_collect)."""
    return [GC] if row == ANONYMISED else []


class TestTheWindowsOfTheLogs(sb.Scenes):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        with open(os.path.join(cls.m3, 'main.qml'), 'w', encoding='utf-8') as f:
            f.write(_SCENE)

    def lives(self, row, steps):
        """The steps in a new process, the switch of the log file on: it comes to its end; the answers of the steps.
        The earlier visits of the collector (see the docstring of the file) are to the youngest objects: before the consent
        (`begun`) and, for the window made by QML, as the work starts."""
        path = tempfile.mkdtemp(prefix='window-slot-data-')
        self.addCleanup(shutil.rmtree, path)
        fl._write_logs(path)
        args = dict(steps=[['switch', True], ['forget', None], *steps], path=path, at_work=row == ANONYMISED)
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
        proc = subprocess.run([sys.executable, '-X', 'faulthandler', '-c', _DRIVER, self.m3, json.dumps(args), fl.ROOT],
                              capture_output=True, text=True, env=env, timeout=240)
        self.assertEqual(proc.returncode, 0, 'the process died: ' + proc.stderr[-6000:])
        (line,) = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
        out = json.loads(line[5:])
        self.assertNotIn('error', out, out.get('error'))
        return out['results'][2:]

    def _one_run(self, *ends, first=(), held='collect', shares=0, text=0, says=0, heard):
        """One run of each row, held at its place `held` with its window watched; `ends` are the steps that bring it to its
        end. The run is over, the window is still there, the collector comes, the window is destroyed. `shares`, `text`,
        `says`: the files and the texts shared, the messages; `heard`: the calls of the window's handler (see the driver)."""
        for row in (FULL, ANONYMISED):
            with self.subTest(row=row):
                r = self.lives(row, [*first, *begun(row, held), *ends, ['gate', [held, False]], IDLE, THERE,
                                     *collected(row), GONE, HEARD, ['counts', None], ['downloads', None], ['shared', None]])
                gone, told, counts, files, shared = r[-5:]
                idle, there = r[-7 - len(collected(row)):][:2]
                self.assertEqual((idle, there, gone), (True, True, True))
                self.assertEqual(told, heard)
                self.assertEqual((len(shared), len(files), counts['plain'], len(counts['toasts']), counts['busy']),
                                 (shares, shares, text, says, False))

    # The run is over when its window closes: the handler is called, and cancels nothing. A run that is cancelled is the one
    # that is waited for at that call, and no other run is cancelled later.
    OVER, CANCELLED = [False], [True]

    def test_the_file_is_shared(self):
        self._one_run(shares=1, says=1, heard=self.OVER)

    def test_the_text_is_shared_below_android_10(self):
        self._one_run(first=[['sdk', 28]], text=1, heard=self.OVER)

    def test_the_log_is_empty(self):
        self._one_run(first=[['reading', 'empty']], says=1, heard=self.OVER)

    def test_the_log_cannot_be_collected(self):
        self._one_run(first=[['reading', 'error']], says=1, heard=self.OVER)

    def test_the_file_cannot_be_saved(self):
        self._one_run(first=[['fail_write', True]], held='write', says=1, heard=self.OVER)

    def test_the_thread_cannot_be_started(self):
        for row in (FULL, ANONYMISED):
            with self.subTest(row=row):
                # (the window has to be watched before the work starts: the consent is the bare signal of its button)
                r = self.lives(row, [['no_threads', True], tap(row), WATCH, YOUNG, ['q', ['accept']], ['until', 'work'],
                                     IDLE, THERE, *collected(row), GONE, HEARD, ['counts', None]])
                self.assertEqual((r[5:8], r[-3:-1]), ([True, True, True], [True, self.OVER]))
                self.assertEqual((r[-1]['toasts'], r[-1]['busy']), (['Could not collect the log'], False))

    def test_it_is_cancelled_before_the_work_starts(self):
        for row in (FULL, ANONYMISED):
            with self.subTest(row=row):
                r = self.lives(row, [tap(row), YOUNG, ['q', ['consentAndClose', CONSENT[row]]], ['until', 'work'], IDLE,
                                     THERE, *collected(row), GONE, HEARD, ['counts', None], ['events', None]])
                self.assertEqual((r[2:6], r[-4:-2]), ([True, True, True, True], [True, self.CANCELLED]))
                self.assertEqual((r[-2]['toasts'], r[-2]['busy']), ([], False))
                self.assertEqual([e for e in r[-1] if e[0] == 'at collect'], [])

    def test_it_is_cancelled_while_the_log_is_collected(self):
        self._one_run(CLOSE, heard=self.CANCELLED)

    def test_it_is_cancelled_while_the_file_is_written(self):
        self._one_run(CLOSE, held='write', heard=self.CANCELLED)

    def test_it_is_cancelled_when_the_work_is_done(self):
        self._one_run(CLOSE, held='ended', heard=self.CANCELLED)

    def test_the_window_is_destroyed_without_closing(self):
        for row in (FULL, ANONYMISED):
            with self.subTest(row=row, when='the log is being collected'):
                heard, _, _, counts, files, shared = self.lives(row, [
                    *begun(row), KILL, GC, HEARD, ['gate', ['collect', False]], ['settle', 0.5], ['counts', None],
                    ['downloads', None], ['shared', None]])[-6:]
                self.assertEqual(heard, self.CANCELLED)
                self.assertEqual((counts['busy'], counts['toasts'], files, shared), (False, [], {}, []))
            with self.subTest(row=row, when='it is on its way out'):  # (the app ends)
                idle, there, _, _, heard, counts, shared = self.lives(row, [
                    *begun(row), ['gate', ['collect', False]], IDLE, THERE, GC, KILL, HEARD, ['counts', None],
                    ['shared', None]])[-7:]
                self.assertEqual((idle, there, heard, len(shared)), (True, True, self.OVER, 1))
                self.assertEqual((counts['consent'], counts['busy']), (False, False))

    def test_a_window_that_goes_late_leaves_the_next_run_alone(self):
        for row, ends, told in ((FULL, [], self.OVER), (ANONYMISED, [], self.OVER), (ANONYMISED, [CLOSE], self.CANCELLED)):
            with self.subTest(row=row, cancelled=bool(ends)):
                r = self.lives(row, [
                    *begun(row), *ends, ['gate', ['collect', False]], IDLE, ['gate', ['collect', True]], ['forget', None],
                    ['q', ['openRow', ANONYMISED]], consent(ANONYMISED), HELD, THERE, *collected(row), GONE, HEARD, NOW,
                    ['gate', ['collect', False]], IDLE, ['shared', None], ['downloads', None]])
                held, there = r[-9 - len(collected(row)):][:2]
                gone, heard, window, _, idle, shared, files = r[-7:]
                self.assertEqual((held, there, gone, heard), (True, True, True, told))
                self.assertEqual((window['windows'], window['collecting']), (1, True))  # the next one waits on
                self.assertEqual((idle, len(shared), len(files)), (True, 1, 1 if ends else 2))

    def test_a_run_and_its_window_are_no_garbage(self):
        """What the crash takes, before it: neither the run nor the Python side of its window waits for the collector."""
        for row in (FULL, ANONYMISED):
            for ends in ([], [CLOSE]):
                with self.subTest(row=row, cancelled=bool(ends)):
                    there, _, found, gone, found_later = self.lives(row, [
                        *begun(row), GC, *ends, ['gate', ['collect', False]], IDLE, THERE, GC, ['garbage', None], GONE,
                        ['garbage', None]])[-5:]
                    self.assertEqual((there, gone), (True, True))
                    self.assertEqual([x for x in found + found_later if x in ('_LogRun', 'QObject')], [])


# --- the window of a withdrawal ------------------------------------------------------------------------------------------

# the scene of test_withdraw_wait up to its steps; the RequestDetails is QML's, inside a page
_WITHDRAWAL = ww._WINDOW[:ww._WINDOW.index('def _steps():')]
_WITHDRAWAL = _one(_WITHDRAWAL, "qmlRegisterType(Dummy, 'org.electrum', 1, 0, 'Dummy')\n",
                   "qmlRegisterType(QERequestDetails, 'org.electrum', 1, 0, 'RequestDetails')\n")
_WITHDRAWAL = _one(_WITHDRAWAL, '    property var wins: []\n', r"""
    property Item page: null
    Component { id: pageOfDetails; Item { property QtObject details: RequestDetails {} } }
    function openPage() { page = pageOfDetails.createObject(app.contentItem) }
    function closePage() { page.destroy() }
    property QtObject watched: null
    Transition { id: longExit; PauseAnimation { duration: 1500 } }
    function watch() { watched = wins[0]; watched.exit = longExit; wins = [] }
    function closeWatched() { watched.close() }
    function there() { return JSON.stringify(watched !== null) }
""")
_WITHDRAWAL = _one(_WITHDRAWAL, 'ApplicationWindow {\n    id: app\n', 'import org.electrum 1.0\n', before=True)
assert _WITHDRAWAL.count('requestDetails: RealDetails') == 1
_WITHDRAWAL = _WITHDRAWAL.replace('requestDetails: RealDetails', 'requestDetails: page.details')
_WITHDRAWAL += r"""
import gc, traceback, weakref
def fails(*error):  # (the thread of the loop would keep the process alive)
    traceback.print_exception(*error)
    sys.stderr.flush()
    os._exit(1)
sys.excepthook = fails
from PyQt6 import sip
from PyQt6.QtCore import QEvent
gc.disable()

wallet_of_page, data_of_page = details._wallet, details._lnurlData
call('openPage')
details = w.property('page').property('details')
assert type(details) is QERequestDetails
details._wallet, details._lnurlData = wallet_of_page, data_of_page

# the earlier visits of the collector: to everything before the tap, to the youngest objects while the invoice is made, to
# everything while the attempt is on its way (then the function was called emptied of its arguments: an exception in a slot)
create_request = WALLET.create_request
def create_and_collect(**kw):
    gc.collect(0)
    return create_request(**kw)
WALLET.create_request = create_and_collect

def state():
    return [details.withdrawState, details.busy, details.withdrawWindow is not None]

out = {}
call('openWindow')
pump(400)
gc.collect()
call('tap', 0)
t0 = time.monotonic()
while SERVER['asked'] < 1 and time.monotonic() - t0 < 20:
    pump(50)
out['asked'] = state()
gc.collect()
answer('error')     # the attempt is over: the record of the app lets go of the RequestDetails, the window shows the error
while SERVER['answered'] < 1 and time.monotonic() - t0 < 20:
    pump(50)
pump(300)
out['answered'] = state() + [len(record._entries)]
call('watch')
if P['page']:       # the page goes first
    gone = weakref.ref(details)
    del details
    call('closePage')
    for _ in range(3):  # (asked for outside the event loop, it waits for the end of that loop)
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
        pump(50)
    out['page gone'] = gone() is None or sip.isdeleted(gone())
out['window there'] = call('there')
gc.collect()
if P['kill']:
    sip.delete(w.property('watched'))
else:
    call('closeWatched')
t0 = time.monotonic()
while call('there') and time.monotonic() - t0 < 20:
    pump(50)
pump(100)
out['window gone'] = not call('there')
if not P['page']:
    out['at the end'] = state()
print('JSON ' + json.dumps({**out, 'qmlErrors': [x for x in said if 'Traceback' in x]}), flush=True)
os._exit(0)
"""


class TestTheWindowOfAWithdrawal(unittest.TestCase):

    def lives(self, **p):
        params = dict({'min': 1000, 'max': 500_000, 'can': 1_000_000, 'page': False, 'kill': False}, **p)
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
        proc = subprocess.run([sys.executable, '-X', 'faulthandler', '-c', _WITHDRAWAL, json.dumps(params)], cwd=ww.ROOT,
                              capture_output=True, text=True, env=env, timeout=240)
        self.assertEqual(proc.returncode, 0, 'the process died: ' + proc.stderr[-6000:])
        (line,) = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
        out = json.loads(line[5:])
        self.assertNotIn('error', out, out.get('error'))
        self.assertEqual((out['asked'], out['answered'], out['window there'], out['window gone'], out['qmlErrors']),
                         (['waiting', True, True], ['error', False, True, 0], True, True, []))
        return out

    def test_the_window_goes_after_the_page_that_opened_it(self):
        for kill in (False, True):
            with self.subTest(kill=kill):
                self.assertTrue(self.lives(page=True, kill=kill)['page gone'])

    def test_a_window_that_goes_before_its_page_leaves_it_free(self):
        for kill in (False, True):
            with self.subTest(kill=kill):
                self.assertEqual(self.lives(kill=kill)['at the end'], ['', False, False])


if __name__ == '__main__':
    unittest.main()
