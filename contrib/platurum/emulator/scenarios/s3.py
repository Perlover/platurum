"""S3 harness-error-detectors (inventory §4 А, P1): the global detectors report what they claim. Here the claim IS the
detectors, so a detector's report is the value compared (brief acceptance 2's exception).

1. Positive control on recorded real crashes (brief D6): track crash-v56-426's control logcat (fixtures/, an excerpt)
   holds 4 deaths of the app — pids 4909, 7047, 8247, 8678 (that track's report §7: one death while places were added,
   then control8's three); its cure logcat holds none (other processes die there: the detector must not count them).
2. Stimuli on the installed build (applied by S3 every time, reverted at its end): HomeTab calls a function that does
   not exist (s3-stim-qml); the history model's initModel, a Python slot Home calls, raises (s3-stim-py).
Named checks (D3), each with its fault — a harness fault appending one line to the run's allowlist:
  s3.fixture.deaths ← s3-blind-death; s3.qml_error ← s3-blind-qml; s3.py_traceback ← s3-blind-py.
Diagnostic: s3.clean_after_revert — after the stimuli are reverted the detectors see nothing.
The planted errors are looked for in the app's log as run_scenario reads it for every other scenario (BR-553 D7, review B
finding 1): the sizes of the app's log files at S3's start, then whatever was written beyond them (Device.app_log_sizes,
app_log_since) — so a reading that sees nothing (run-as answering nothing: no file, no line) turns S3 red, not the other
scenarios' detectors quiet.
"""
import os
import time

from emutest import detectors
from emutest.runner import HERE, Check
from emutest.device import HarnessError

ID = 'S3'
TITLE = 'harness-error-detectors'
BOOTS = True
DETECTORS = False     # S3 reads the detectors itself: its window holds the planted errors on purpose
FAULTS = {'s3-blind-death': 's3.fixture.deaths', 's3-blind-qml': 's3.qml_error', 's3-blind-py': 's3.py_traceback'}
STIMULI = ('s3-stim-qml', 's3-stim-py')
CONTROL_DEATHS = [4909, 7047, 8247, 8678]
PLANTED_QML = 'platurumPlantedS3'
PLANTED_PY = 'planted by the emulator harness (S3)'
WAIT_S = 20


def fixture(name):
    with open(os.path.join(HERE, 'fixtures', name), encoding='utf-8') as f:
        return f.read().split('\n')


def fixture_check(allowlist):
    control = detectors.deaths(fixture('crash-v56-426-control.logcat.txt'), allowlist)
    cure = detectors.deaths(fixture('crash-v56-426-cure.logcat.txt'), allowlist)
    ok = control == CONTROL_DEATHS and cure == []
    msg = '' if ok else (f'detector blind: planted deaths not reported — control: expected {CONTROL_DEATHS}, got {control}; '
                         f'cure: expected [], got {cure}')
    return Check('s3.fixture.deaths', ok, msg)


def run(ctx):
    al = ctx.allowlist()
    checks = [fixture_check(al)]
    sizes = ctx.dev.app_log_sizes()
    py = [ctx.faults[f]['target'] for f in STIMULI if ctx.faults[f]['layer'] == 'py']
    for f in STIMULI:
        ctx.overlay(f)
    try:
        ctx.boot(py_targets=py)
        ctx.check_overlaid(list(STIMULI))
        time.sleep(WAIT_S)
        lines = ctx.dev.app_log_since(sizes)
        hits = detectors.scan_applog(lines, al)
        qml = [l for k, l in hits if k == 'qml' and PLANTED_QML in l and 'HomeTab.qml' in l]
        ok = bool(qml)
        planted_in_log = sum(PLANTED_QML in l for l in lines)
        checks.append(Check('s3.qml_error', ok, '' if ok else
                            f'detector blind: the planted QML error (HomeTab.qml, {PLANTED_QML}) was not reported '
                            f'(it is in the app log {planted_in_log} times)'))
        # a traceback or ERROR hit within the 40 lines before the planted exception's own line
        idx = [i for i, l in enumerate(lines) if PLANTED_PY in l and 'RuntimeError' in l]
        hit_lines = {l for k, l in hits if k in ('traceback', 'error')}
        ok = any(any(lines[j] in hit_lines for j in range(max(0, i - 40), i + 1)) for i in idx)
        checks.append(Check('s3.py_traceback', ok, '' if ok else
                            f'detector blind: the planted Python exception was not reported '
                            f'(its line is in the app log {len(idx)} times)'))
    finally:
        for f in STIMULI:
            ctx.revert(f)
    ctx.boot(py_targets=py)
    ok, _ = ctx.check_reverted(list(STIMULI))
    if not ok:
        raise HarnessError('S3: the stimuli were not reverted (sha256 of the restored files differ)')
    off = ctx.dev.logcat_offset()
    time.sleep(WAIT_S)
    clean = ctx.allowlist()
    after = detectors.scan_applog(ctx.dev.app_log(ctx.dev.pid() or 0), clean) + \
        detectors.scan_logcat(ctx.dev.logcat_since(off), clean, stopped_pids=ctx.dev.stopped_pids)
    checks.append(Check('s3.clean_after_revert', not after,
                        '' if not after else f'{len(after)} detector hits after the revert: {after[:3]}', diagnostic=True))
    return checks
