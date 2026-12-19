"""The global detectors (inventory §2.6, plan check §3.5 / brief D4): a hit turns its scenario red and is never retried.

Inputs are lines: the session's logcat (read from the scenario's start offset) and the app's own log file of the
running pid (files/data/…/logs/electrum_log_<stamp>_<pid>.log). Known harmless lines are in allowlist.txt (one regular
expression per line, `#` comments): a line matching any of them is not a hit.
"""
import re

PACKAGE = 'app.platurum.test.electrum'

LOGCAT_PATTERNS = (
    ('jni', re.compile(r'JNI DETECTED ERROR')),
    ('fatal_signal', re.compile(r'Fatal signal \d+ .* pid (\d+) \(')),
    ('fatal_exception', re.compile(r'FATAL EXCEPTION')),
    ('anr', re.compile(r'ANR in ' + re.escape(PACKAGE))),
    ('death', re.compile(r'Process ' + re.escape(PACKAGE) + r' \(pid (\d+)\) has died')),
)
CHECKJNI = 'Late-enabling -Xcheck:jni'

# the app's log: `<stamp> | <LEVEL> | <logger> | <message>`; a logger's name may hold spaces (`lnpeer.Peer.[<wallet>, <the
# transport>]`, electrum/lnpeer.py diagnostic_name — BR-553: such a line was no record before, so its ERROR was not seen and
# it ran into the traceback above it)
_APPLOG = re.compile(r'^\S+ \|\s*([A-Z]+) \| ([^|]+) \| (.*)$')
_QML_LOC = re.compile(r'\.qml:\d+(?::\d+)?:? ')
_QML_ERROR_WORDS = ('TypeError', 'ReferenceError', 'SyntaxError', 'RangeError', 'is not a function', 'is not defined',
                    'Cannot read propert', 'Unable to assign', 'Cannot assign', 'Error:')
# BR-640 (track android-490, plan v3 D10): the app runs without a part it must have — asyncio's executor of daemon workers
# (BR-110: run_electrum logs `default executor: <daemon workers, or why the stock executor stayed>`; a new CPython whose
# thread pool the class does not know keeps the stock one) or the Google Drive glue of the play build
# (electrum/gui/qml/play/__init__.py: `cloud: the Java glue is missing, no cloud: <error>`)
_EXECUTOR_LINE = 'default executor: '
_EXECUTOR_OK = 'daemon workers'
_CLOUD_GLUE_MISSING = 'cloud: the Java glue is missing'


def load_allowlist(path_or_lines) -> list:
    if isinstance(path_or_lines, str):
        with open(path_or_lines, encoding='utf-8') as f:
            lines = f.read().split('\n')
    else:
        lines = list(path_or_lines)
    return [re.compile(l) for l in (x.strip() for x in lines) if l and not l.startswith('#')]


def allowed(line: str, allowlist) -> bool:
    return any(p.search(line) for p in allowlist)


# `E AndroidRuntime: …` in `logcat -v threadtime`: the pid and the message
_RUNTIME = re.compile(r'^\S+ \S+\s+(\d+)\s+\d+ E AndroidRuntime\s*: (.*)$')
_PROCESS = re.compile(r'^Process: ([^,\s]+)')


def foreign_exception(lines, i) -> bool:
    """BR-545: the FATAL EXCEPTION at lines[i] is another process's. Android writes `Process: <name>, PID: <n>` next for
    an app's process, and `PID: <n>` alone for one that is no app (`uiautomator`, recorded 10.12.2026,
    fixtures/uiautomator-fatal.logcat.txt). The app's own processes: the package and `<package>:<name>`. Neither line
    there: not told apart, so it counts as ours"""
    m = _RUNTIME.match(lines[i])
    if not m:
        return False
    for line in lines[i + 1:i + 20]:      # other processes' lines may stand between
        n = _RUNTIME.match(line)
        if not n or n.group(1) != m.group(1):
            continue
        p = _PROCESS.match(n.group(2))
        if p:
            return p.group(1) != PACKAGE and not p.group(1).startswith(PACKAGE + ':')
        return n.group(2).startswith('PID: ')
    return False


def scan_logcat(lines, allowlist, *, stopped_pids=()):
    """hits in logcat lines: (kind, line). A death of a pid the harness itself stopped is not a hit, nor a FATAL EXCEPTION
    of another process (foreign_exception)."""
    lines = list(lines)
    hits = []
    for i, line in enumerate(lines):
        if allowed(line, allowlist):
            continue
        for kind, pat in LOGCAT_PATTERNS:
            m = pat.search(line)
            if not m:
                continue
            if kind == 'death' and int(m.group(1)) in stopped_pids:
                continue
            if kind == 'fatal_exception' and foreign_exception(lines, i):
                continue
            if kind == 'fatal_signal' and PACKAGE[-15:] not in line and PACKAGE not in line:
                continue
            hits.append((kind, line))
    return hits


def deaths(lines, allowlist) -> list:
    """the pids of the app that died (a fatal signal or the system's «has died»), in order of first sight"""
    pids = []
    for kind, line in scan_logcat(lines, allowlist):
        if kind in ('fatal_signal', 'death'):
            for _, pat in LOGCAT_PATTERNS:
                m = pat.search(line)
                if m and m.groups():
                    pid = int(m.group(1))
                    if pid not in pids:
                        pids.append(pid)
                    break
    return pids


TRACEBACK = 'Traceback (most recent call last)'


def traceback_final(block) -> str:
    """the final exception line of a traceback block (the header up to the next record of the log): its last line
    that is not indented and is no header or chaining sentence"""
    final = ''
    for line in block:
        s = line.rstrip()
        if not s or s[0].isspace() or s.startswith(TRACEBACK) or s.startswith('During handling of the above') \
                or s.startswith('The above exception was the direct cause'):
            continue
        final = s
    return final


def scan_applog(lines, allowlist):
    """hits in the app's log: (kind, line) — 'error' (an ERROR line), 'traceback', 'qml' (a QML error with its .qml
    location, logged by the GUI as a warning), 'executor' (the app kept asyncio's stock executor: any `default executor:`
    record but `daemon workers`), 'cloud_glue' (the play build found no Java glue of its Google Drive place).
    BR-462 (amendment A1): a traceback is judged by its BLOCK — the header and the lines up to the next record (a
    chained traceback is one block) — and passes only when `traceback: <its final exception line>` matches an
    allowlist entry (the allowlist's `^traceback: ` entries name an exception class; no log line starts so)"""
    lines = list(lines)
    hits = []
    i = 0
    while i < len(lines):
        line = lines[i]
        i += 1
        if line.startswith(TRACEBACK):
            block = [line]
            while i < len(lines) and not _APPLOG.match(lines[i]):
                block.append(lines[i])
                i += 1
            if not allowed('traceback: ' + traceback_final(block), allowlist):
                hits.append(('traceback', line))
            continue
        if allowed(line, allowlist):
            continue
        m = _APPLOG.match(line)
        if not m:
            continue
        level, _logger, msg = m.groups()
        if msg.startswith(_EXECUTOR_LINE) and msg[len(_EXECUTOR_LINE):].strip() != _EXECUTOR_OK:
            hits.append(('executor', line))
        elif msg.startswith(_CLOUD_GLUE_MISSING):
            hits.append(('cloud_glue', line))
        elif level in ('ERROR', 'CRITICAL'):
            hits.append(('error', line))
        elif _QML_LOC.search(msg) and any(w in msg for w in _QML_ERROR_WORDS):
            hits.append(('qml', line))
    return hits
