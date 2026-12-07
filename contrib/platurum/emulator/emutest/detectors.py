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

# the app's log: `<stamp> | <LEVEL> | <logger> | <message>`
_APPLOG = re.compile(r'^\S+ \|\s*([A-Z]+) \| (\S+) \| (.*)$')
_QML_LOC = re.compile(r'\.qml:\d+(?::\d+)?:? ')
_QML_ERROR_WORDS = ('TypeError', 'ReferenceError', 'SyntaxError', 'RangeError', 'is not a function', 'is not defined',
                    'Cannot read propert', 'Unable to assign', 'Cannot assign', 'Error:')


def load_allowlist(path_or_lines) -> list:
    if isinstance(path_or_lines, str):
        with open(path_or_lines, encoding='utf-8') as f:
            lines = f.read().split('\n')
    else:
        lines = list(path_or_lines)
    return [re.compile(l) for l in (x.strip() for x in lines) if l and not l.startswith('#')]


def allowed(line: str, allowlist) -> bool:
    return any(p.search(line) for p in allowlist)


def scan_logcat(lines, allowlist, *, stopped_pids=()):
    """hits in logcat lines: (kind, line). A death of a pid the harness itself stopped is not a hit."""
    hits = []
    for line in lines:
        if allowed(line, allowlist):
            continue
        for kind, pat in LOGCAT_PATTERNS:
            m = pat.search(line)
            if not m:
                continue
            if kind == 'death' and int(m.group(1)) in stopped_pids:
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
    location, logged by the GUI as a warning).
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
        if level in ('ERROR', 'CRITICAL'):
            hits.append(('error', line))
        elif _QML_LOC.search(msg) and any(w in msg for w in _QML_ERROR_WORDS):
            hits.append(('qml', line))
    return hits
