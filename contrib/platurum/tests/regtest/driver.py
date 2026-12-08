#!/usr/bin/env python3
# Platurum (BR-509): the driver INSIDE the regtest container (leaf.sh starts it) — Electrum's own regtest suite
# (tests/regtest.py driving tests/regtest/regtest.sh) on a stand that lives on the container's loopback only:
#   bitcoind     tests/regtest/run_bitcoind.sh as upstream runs it (RPC 18554, 150 blocks, wallet test_wallet)
#   electrumx    tests/regtest/run_electrumx.sh as upstream runs it (TCP 51001)
#   agents       alice, bob, carol: ./run_electrum --regtest -D /tmp/<agent> (the scenarios start and stop them)
# One pytest process per scenario (a hang ends at its own deadline and names itself; the next one starts clean), each
# followed by the removal of every Electrum process the scenario left. Results: <out>/results.json, <out>/table.md,
# <out>/cases/<Class>.<test>.log, and for a red the agents' log files under <out>/cases/<Class>.<test>.agents/.
#
# usage: driver.py <src> <out> <runner dir> [--cases "<tokens>"] [--not-for-fork skip|run] [--case-timeout <s>]
#   <tokens>  space/comma separated; a scenario is selected when a token equals its class, its test name or
#             <Class>::<test>; empty = all. A token that selects nothing is an error (exit 2), never a silent empty run.
import argparse
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time

AGENTS = ('alice', 'bob', 'carol')
BTC_CLI = ['bitcoin-cli', '-rpcuser=doggman', '-rpcpassword=donkey', '-rpcport=18554', '-regtest']


def log(msg):
    print(f'regtest-driver: {msg}', flush=True)


def wait_for(what, check, timeout):
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        try:
            if check():
                return True
        except Exception:
            pass
        time.sleep(1)
    log(f'STAND FAILED: {what} not ready within {timeout} s')
    return False


def start_stand(src, out, env):
    stand = os.path.join(out, 'stand')
    os.makedirs(stand, exist_ok=True)
    procs = []
    for name, script in (('bitcoind', 'run_bitcoind.sh'), ('electrumx', 'run_electrumx.sh')):
        fh = open(os.path.join(stand, f'{name}.log'), 'w')
        procs.append(subprocess.Popen(['bash', f'tests/regtest/{script}'], cwd=src, env=env, stdout=fh,
                                      stderr=subprocess.STDOUT, start_new_session=True))
        if name == 'bitcoind':
            def chain_ready():
                r = subprocess.run(BTC_CLI + ['getblockcount'], capture_output=True, text=True, env=env)
                return r.returncode == 0 and int(r.stdout.strip()) >= 150
            if not wait_for('bitcoind (150 blocks)', chain_ready, 180):
                return None
        else:
            def ex_ready():
                with open(os.path.join(stand, 'electrumx.log'), errors='replace') as f:
                    return 'TCP server listening' in f.read()
            if not wait_for('electrumx (TCP 51001)', ex_ready, 180):
                return None
    log('stand up: bitcoind (RPC 18554, 150 blocks) and electrumx (TCP 51001) on 127.0.0.1')
    return procs


def collect(src, env):
    r = subprocess.run([sys.executable, '-m', 'pytest', '--collect-only', '-q', '-p', 'no:cacheprovider',
                        'tests/regtest.py'], cwd=src, env=env, capture_output=True, text=True)
    ids = [l.strip() for l in r.stdout.splitlines() if l.startswith('tests/regtest.py::')]
    if r.returncode != 0 or not ids:
        log(f'COLLECTION FAILED (rc={r.returncode}):\n{r.stdout[-3000:]}\n{r.stderr[-3000:]}')
        sys.exit(1)
    return [i[len('tests/regtest.py::'):] for i in ids]


def read_skips(path):
    skips = {}
    for line in open(path):
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        case, _, reason = line.partition('|')
        skips[case.strip()] = reason.strip()
    return skips


def select(cases, tokens):
    if not tokens:
        return cases
    chosen, unknown = [], []
    for t in tokens:
        hit = [c for c in cases if t in (c, c.split('::')[0], c.split('::')[1])]
        if not hit:
            unknown.append(t)
        chosen += [c for c in hit if c not in chosen]
    if unknown:
        log(f'CASES: no scenario matches {unknown}; known: {", ".join(cases)}')
        sys.exit(2)
    return [c for c in cases if c in chosen]


def kill_leftovers():
    """Every process a scenario left (an Electrum daemon a failed stop left, a detached lnpay): not the stand."""
    me = os.getpid()
    victims = []
    for pid in os.listdir('/proc'):
        if not pid.isdigit() or int(pid) == me:
            continue
        try:
            cmd = open(f'/proc/{pid}/cmdline', 'rb').read().replace(b'\0', b' ').decode(errors='replace')
        except OSError:
            continue
        if 'run_electrum' in cmd:
            victims.append((int(pid), cmd.strip()))
    for pid, _cmd in victims:
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
    return victims


def failing_step(text, src):
    """The step of regtest.sh that failed, from bash-env.sh's lines, with the source line it points at."""
    lines = open(os.path.join(src, 'tests/regtest/regtest.sh')).read().splitlines()
    exits = [l for l in text.splitlines() if l.startswith('REGTEST-EXIT ')]
    steps = [l for l in text.splitlines() if l.startswith('REGTEST-STEP ')]
    if not exits:
        return None
    m = re.match(r'REGTEST-EXIT rc=(\d+): (.*) \| lines (.*) \| functions (.*)$', exits[-1])
    if not m:
        return exits[-1]
    rc, cmd, callers, funcs = m[1], m[2], m[3].split(), m[4].split()
    if funcs and funcs[0] != 'main':
        # an `exit` inside a wait helper: the caller's line names the step
        line = int(callers[0]) if callers else 0
        src_line = lines[line - 1].strip() if 0 < line <= len(lines) else '?'
        return f'regtest.sh:{line} `{src_line}` → {funcs[0]}() ended the script with rc={rc}'
    last = steps[-1] if steps else ''
    m2 = re.match(r'REGTEST-STEP rc=(\d+) line (\d+): (.*)$', last)
    if m2 and m2[1] == rc:
        line = int(m2[2])
        src_line = lines[line - 1].strip() if 0 < line <= len(lines) else '?'
        return f'regtest.sh:{line} `{src_line}` failed with rc={rc}'
    return f'the script ended with rc={rc} at `{cmd}`'


def excerpt(text, n=25):
    out = []
    for l in text.splitlines():
        parts = [p for p in l.split('\r') if p.strip()]
        if parts:
            out.append(parts[-1][:300])
    keep = [l for l in out if not l.startswith('REGTEST-STEP ')]
    return keep[-n:]


def run_case(case, src, out, env, timeout):
    safe = case.replace('::', '.')
    logpath = os.path.join(out, 'cases', f'{safe}.log')
    t0 = time.monotonic()
    wall0 = time.time() - 1
    with open(logpath, 'w') as fh:
        try:
            p = subprocess.run(['timeout', '--kill-after=30', str(timeout), sys.executable, '-m', 'pytest', '-s', '-q',
                                '-p', 'no:cacheprovider', '--tb=short', f'tests/regtest.py::{case}'],
                               cwd=src, env=env, stdout=fh, stderr=subprocess.STDOUT)
            rc = p.returncode
        except Exception as e:
            fh.write(f'\nregtest-driver: could not run: {e}\n')
            rc = -1
    secs = round(time.monotonic() - t0, 1)
    text = open(logpath, errors='replace').read()
    passed = rc == 0 and re.search(r'^1 passed', text, re.M) is not None
    res = {'case': case, 'seconds': secs, 'rc': rc, 'log': os.path.relpath(logpath, out)}
    if passed:
        res['result'] = 'PASS'
    else:
        res['result'] = 'FAIL'
        res['timeout'] = rc in (124, 137)
        step = failing_step(text, src)
        if res['timeout']:
            step = f'the scenario passed its deadline of {timeout} s (killed)' + (f'; last step: {step}' if step else '')
        sub = re.findall(r"self\.run_shell\(\[([^\]]*)\]", text)
        res['phase'] = sub[-1] if sub else None
        res['step'] = step or 'not named (no REGTEST-EXIT line: the failure is outside regtest.sh — see the log)'
        res['excerpt'] = excerpt(text)
        adir = os.path.join(out, 'cases', f'{safe}.agents')
        for a in AGENTS:   # only the log files this scenario wrote (an agent it did not use keeps an older one)
            ld = f'/tmp/{a}/regtest/logs'
            for f in (sorted(os.listdir(ld)) if os.path.isdir(ld) else []):
                if os.path.getmtime(os.path.join(ld, f)) >= wall0:
                    os.makedirs(os.path.join(adir, a), exist_ok=True)
                    shutil.copy2(os.path.join(ld, f), os.path.join(adir, a, f))
        if os.path.isdir(adir):
            res['agent_logs'] = os.path.relpath(adir, out)
    left = kill_leftovers()
    if left:
        res['leftovers_killed'] = [c for _p, c in left]
    shutil.rmtree(env['REGTEST_SCREEN_DIR'], ignore_errors=True)
    return res


def table(results, total, meta):
    rows = ['| # | scenario | result | time, s | failing step / reason |', '|---|---|---|---|---|']
    for i, r in enumerate(results, 1):
        detail = r.get('reason') or r.get('step') or ''
        if r['result'] == 'FAIL' and r.get('phase'):
            detail = f"phase [{r['phase']}]: {detail}"
        detail = detail.replace('|', '\\|')
        rows.append(f"| {i} | `{r['case']}` | {r['result']} | {r.get('seconds', '—')} | {detail} |")
    counts = {k: sum(1 for r in results if r['result'] == k) for k in ('PASS', 'FAIL', 'SKIP-for-fork')}
    head = [f"Electrum regtest suite on {meta['tree']}: {len(results)} scenarios — PASS {counts['PASS']}, "
            f"FAIL {counts['FAIL']}, SKIP-for-fork {counts['SKIP-for-fork']}; wall time {total} s "
            f"(stand {meta['stand_seconds']} s)", '']
    reds = []
    for r in results:
        if r['result'] == 'FAIL':
            reds += ['', f"### FAIL `{r['case']}` ({r['seconds']} s, rc {r['rc']})", '',
                     f"- step: {r['step']}", f"- log: `{r['log']}`" + (f", agents' logs: `{r['agent_logs']}`"
                                                                         if r.get('agent_logs') else ''),
                     '', '```', *r['excerpt'], '```']
    return '\n'.join(head + rows + reds) + '\n'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('src')
    ap.add_argument('out')
    ap.add_argument('runner')
    ap.add_argument('--cases', default='')
    ap.add_argument('--not-for-fork', choices=('skip', 'run'), default='skip')
    ap.add_argument('--case-timeout', type=int, default=1200)
    ap.add_argument('--tree', default='?')
    a = ap.parse_args()
    t_start = time.monotonic()
    os.makedirs(os.path.join(a.out, 'cases'), exist_ok=True)
    env = dict(os.environ)
    env.update(HOME='/tmp', PYTHONDONTWRITEBYTECODE='1', PATH=f"{a.runner}/stand-ins:{env.get('PATH', '/usr/bin:/bin')}",
               REGTEST_SCREEN_DIR='/tmp/regtest-screen')
    for tool in ('stand-ins/screen',):   # the runner's own stand-ins must run (a lost exec bit once read as a scenario's red)
        if not os.access(os.path.join(a.runner, tool), os.X_OK):
            log(f'RUNNER BROKEN: {a.runner}/{tool} is not executable')
            sys.exit(3)
    cases = collect(a.src, env)
    tokens = [t for t in re.split(r'[\s,]+', a.cases) if t]
    chosen = select(cases, tokens)
    skips = read_skips(os.path.join(a.runner, 'not-for-fork.txt'))
    unknown_skips = [s for s in skips if s not in cases]
    if unknown_skips:
        log(f'not-for-fork.txt names scenarios that do not exist: {unknown_skips}')
        sys.exit(2)
    log(f'{len(cases)} scenarios collected, {len(chosen)} selected')
    procs = start_stand(a.src, a.out, env)
    stand_seconds = round(time.monotonic() - t_start, 1)
    if procs is None:
        sys.exit(3)
    case_env = dict(env, BASH_ENV=os.path.join(a.runner, 'bash-env.sh'))
    results = []
    for case in chosen:
        if case in skips and a.not_for_fork == 'skip':
            results.append({'case': case, 'result': 'SKIP-for-fork', 'reason': skips[case]})
            log(f'{case}: SKIP-for-fork')
            continue
        log(f'{case}: running')
        r = run_case(case, a.src, a.out, case_env, a.case_timeout)
        if case in skips:
            r['reason'] = f"(not-for-fork, run on request) {skips[case]}"
        results.append(r)
        log(f"{case}: {r['result']} in {r['seconds']} s" + (f" — {r['step']}" if r['result'] == 'FAIL' else ''))
        with open(os.path.join(a.out, 'results.json'), 'w') as f:
            json.dump({'partial': True, 'results': results}, f, indent=1)
    total = round(time.monotonic() - t_start, 1)
    meta = {'tree': a.tree, 'stand_seconds': stand_seconds, 'total_seconds': total, 'selected': chosen,
            'collected': cases}
    with open(os.path.join(a.out, 'results.json'), 'w') as f:
        json.dump({'partial': False, 'meta': meta, 'results': results}, f, indent=1)
    with open(os.path.join(a.out, 'table.md'), 'w') as f:
        f.write(table(results, total, meta))
    for p in procs:
        try:
            os.killpg(p.pid, signal.SIGTERM)
        except OSError:
            pass
    sys.exit(1 if any(r['result'] == 'FAIL' for r in results) else 0)


if __name__ == '__main__':
    main()
