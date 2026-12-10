"""Platurum (BR-458): the launcher of the harness's runner (emutest). `python3 -I -B emu.py <command> …`

  prepare    host, before any queue or emulator: check every fault of the run on REF's own files (stale → exit 4)
  check-apk  host, after the build or its reuse: the APK's QML fault targets equal REF's (E13); the APK's sha256
  run        inside the emulator container (session.sh): the scenarios, `prove`, the verdict
  verdict    host: print a verdict and validate its form
  smoke-gate host, the release command (BR-534): is there a green smoke of a commit covering every scenario of the
             harness at that commit, run by an unmodified harness? exit 0 (one line: the evidence) or 1 (the refusal
             and the command to run)
  redact-log host, the session's cleanup: a log of the run copied to the evidence, redacted line by line (review round
             1 R3); no wordlist, no copy
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)   # -I leaves the script's directory off sys.path


def read_env(path):
    out = {}
    for line in open(path, encoding='utf-8'):
        line = line.strip()
        if line and not line.startswith('#') and '=' in line:
            k, v = line.split('=', 1)
            out[k] = v
    return out


def cmd_prepare(a):
    from emutest import faults
    from emutest.runner import load_scenario
    ids = []
    for sid in a.scenarios:
        scen = load_scenario(sid)
        ids += list(scen.STIMULI)
        if a.target == 'prove':
            ids += list(scen.FAULTS)
    loaded = [faults.load(os.path.join(HERE, 'faults', f'{i}.json')) for i in dict.fromkeys(ids)]
    os.makedirs(a.out, exist_ok=True)
    try:
        metas = faults.prepare(a.repo, a.ref, loaded, a.out)
    except faults.FaultError as e:
        print(f'emulator: {e}', file=sys.stderr)
        with open(os.path.join(a.evidence, 'stale.txt'), 'w') as f:
            f.write(str(e) + '\n')
        return e.exit_code
    with open(os.path.join(a.out, 'index.json'), 'w') as f:
        json.dump(metas, f, indent=1)
    head = subprocess.run(['git', '-C', HERE, 'rev-parse', 'HEAD'], capture_output=True, text=True).stdout.strip()
    dirty = subprocess.run(['git', '-C', HERE, 'status', '--porcelain', '--', '.'], capture_output=True, text=True).stdout
    with open(os.path.join(os.path.dirname(a.out), 'run.json'), 'w') as f:
        json.dump({'ref': a.ref, 'target': a.target, 'scenarios': a.scenarios,
                   'harness_commit': head + ('-dirty' if dirty.strip() else '')}, f)
    print(f'emulator: faults checked on {a.ref[:9]}: {", ".join(metas) or "none"}')
    return 0


def cmd_check_apk(a):
    from emutest import faults
    idx = os.path.join(a.faults, 'index.json')
    metas = json.load(open(idx))
    try:
        faults.check_apk(a.apk, metas)
    except faults.FaultError as e:
        print(f'emulator: harness error: {e}', file=sys.stderr)
        return 3
    json.dump(metas, open(idx, 'w'), indent=1)
    run = os.path.join(os.path.dirname(a.faults), 'run.json')
    r = json.load(open(run))
    r['apk_sha256'] = hashlib.sha256(open(a.apk, 'rb').read()).hexdigest()
    json.dump(r, open(run, 'w'))
    print(f'emulator: APK checked against REF ({len(metas)} faults), sha256 {r["apk_sha256"]}')
    return 0


def cmd_run(a):
    from emutest import runner
    r = json.load(open(os.path.join(a.work, 'run.json')))
    env = read_env(os.path.join(HERE, 'images.env'))
    a.ref = r['ref']
    a.apk_sha256 = r.get('apk_sha256', '')
    a.harness_commit = r.get('harness_commit', '')
    a.emu_image = env.get('EMU_IMAGE')
    a.stand_image = env.get('STAND_IMAGE')
    return runner.run(a)


def cmd_verdict(a):
    from emutest import verdict
    if not a.evidence:
        print('emulator: EVIDENCE=<dir> is required', file=sys.stderr)
        return 2
    v = json.load(open(os.path.join(a.evidence, 'verdict.json')))
    sys.stdout.write(verdict.text(v))
    problems = verdict.validate(v)
    for p in problems:
        print(f'verdict malformed: {p}', file=sys.stderr)
    return 2 if problems else v['exit']


# ---------- the release gate (BR-534) ----------
# The release command (contrib/platurum/release/release-tag.sh) builds nothing unless this accepts the tag's commit.
# Not in emutest/: a change here leaves `harness.emutest` (the tree hash every proof records) as it was.

SCENARIOS_DIR = 'contrib/platurum/emulator/scenarios'


def scenarios_at(repo, commit):
    """the scenario ids of the harness at `commit` (its scenarios/s<n>.py, in number order); [] without one"""
    r = subprocess.run(['git', '-C', repo, 'ls-tree', '--name-only', f'{commit}:{SCENARIOS_DIR}'],
                       capture_output=True, text=True)
    if r.returncode != 0:
        return []
    nums = sorted(int(m.group(1)) for m in (re.fullmatch(r's([1-9][0-9]*)\.py', n) for n in r.stdout.split()) if m)
    return [f'S{n}' for n in nums]


def span(ids):
    """ids in number order, consecutive ones joined: S1 S2 S3 S5 -> 'S1-S3, S5'"""
    out, run = [], []
    for sid in ids + [None]:
        if sid is not None and run and int(sid[1:]) == int(run[-1][1:]) + 1:
            run.append(sid)
            continue
        if run:
            out.append(run[0] if len(run) == 1 else f'{run[0]}-{run[-1]}')
        run = [sid]
    return ', '.join(out)


def smoke_reasons(v, scenario_ids):
    """why the verdict `v` is not a green smoke covering every id of scenario_ids, run by an unmodified harness ([]:
    it is one). Its form is judged first, by the harness's own validation (verdict.validate, as `emu.py verdict`)."""
    from emutest import verdict
    try:
        problems = verdict.validate(v)
    except Exception as e:   # a field of the wrong type: not a verdict this harness wrote
        return [f'not a verdict of this harness ({type(e).__name__})']
    if problems:
        return ['rejected by emu.py verdict: ' + '; '.join(problems)]
    out = []
    if v['result'] != 'green' or v['exit'] != 0:
        out.append(f'result {v["result"]} (exit {v["exit"]})')
    # `prepare` marks the harness's checkout `<HEAD>-dirty` when its files differed from HEAD at run time: such a run
    # ran edited tests, not the ones of any commit. A clean run from another checkout's HEAD stays a run of committed
    # tests (harness.commit is not required to be the ref).
    hc = v['harness'].get('commit') if isinstance(v['harness'], dict) else None
    if isinstance(hc, str) and hc.endswith('-dirty'):
        out.append(f'harness modified at run time ({hc})')
    if v['target'] != 'smoke':   # what a prove covered is not a smoke's coverage: nothing more to say of it
        return [f'target {v["target"]}, not smoke'] + out
    status = {s.get('id'): s.get('status') for s in v['scenarios'] if isinstance(s, dict)}
    missing = [s for s in scenario_ids if s not in status]
    if missing:
        out.append(f'{span(missing)} not run (a smoke narrowed by ONLY=)')
    not_green = [f'{s} {status[s]}' for s in scenario_ids if s in status and status[s] != 'green']
    if not_green:
        out.append('not green: ' + ', '.join(not_green))
    return out


def smoke_gate(runs, commit, scenario_ids):
    """(accepted, rejected) over the evidence dirs in `runs`: accepted — the names of the dirs holding a green smoke of
    `commit` (the FULL sha) covering every id of scenario_ids, its harness unmodified (smoke_reasons), in name order;
    rejected — (name, reason) of every other
    dir of this commit: a verdict.json whose ref is `commit`, or a dir named `<commit[:9]>-...` without such a verdict.
    The verdicts of other commits count for nothing."""
    accepted, rejected = [], []
    for name in sorted(os.listdir(runs)) if os.path.isdir(runs) else []:
        ours = name.startswith(commit[:9] + '-')
        d = os.path.join(runs, name)
        path = os.path.join(d, 'verdict.json')
        if not os.path.isfile(path):
            if ours and os.path.isdir(d):
                rejected.append((name, 'no verdict.json (an interrupted run)'))
            continue
        try:
            with open(path, encoding='utf-8') as f:
                v = json.load(f)
        except (OSError, ValueError) as e:
            if ours:
                rejected.append((name, f'verdict.json unreadable ({type(e).__name__})'))
            continue
        ref = v.get('ref') if isinstance(v, dict) else None
        if ref != commit:
            if ours:
                rejected.append((name, f'its ref is {ref!r}, not {commit}'))
            continue
        reasons = smoke_reasons(v, scenario_ids)
        if reasons:
            rejected.append((name, '; '.join(reasons)))
        else:
            accepted.append(name)
    return accepted, rejected


def cmd_smoke_gate(a):
    if not re.fullmatch(r'[0-9a-f]{40}', a.commit):
        print(f'refused: --commit must be a full sha, got {a.commit!r}')
        return 2
    ids = scenarios_at(a.repo, a.commit)
    if not ids:
        print(f'refused: {a.commit} carries no emulator harness (no {SCENARIOS_DIR}/s<n>.py): '
              'there is no list of the scenarios its smoke must cover')
        return 1
    accepted, rejected = smoke_gate(a.runs, a.commit, ids)
    if accepted:
        print(f'emulator: green smoke of {a.commit} ({span(ids)}): {os.path.join(a.runs, accepted[-1])}')
        return 0
    print(f'refused: no green emulator smoke of {a.commit} covering {span(ids)} in {a.runs}; '
          f'run make -C contrib/platurum/emulator smoke REF={a.commit} (in the background), then this command again')
    for name, why in rejected:
        print(f'  {name}: {why}')
    return 1


def cmd_redact_log(a):
    from emutest import redact
    if not os.path.isfile(a.wordlist):
        print(f'emulator: {a.src} not copied: no BIP39 list at {a.wordlist}', file=sys.stderr)
        return 2
    seed = redact.load_seed(a.seed) if os.path.isfile(a.seed) else []
    redact.redact_file(a.src, a.dst, seed, redact.load_wordlist(a.wordlist))
    return 0


def main():
    p = argparse.ArgumentParser(prog='emu.py')
    sub = p.add_subparsers(dest='cmd', required=True)
    s = sub.add_parser('prepare')
    s.add_argument('--repo', required=True)
    s.add_argument('--ref', required=True)
    s.add_argument('--target', choices=('smoke', 'prove'), required=True)
    s.add_argument('--scenarios', nargs='+', required=True)
    s.add_argument('--out', required=True)
    s.add_argument('--evidence', required=True)
    s = sub.add_parser('check-apk')
    s.add_argument('--apk', required=True)
    s.add_argument('--faults', required=True)
    s = sub.add_parser('run')
    s.add_argument('--run', required=True)
    s.add_argument('--apk', required=True)
    s.add_argument('--work', required=True)
    s.add_argument('--evidence', required=True)
    s.add_argument('--target', choices=('smoke', 'prove'), required=True)
    s.add_argument('--scenarios', nargs='+', required=True)
    s = sub.add_parser('verdict')
    s.add_argument('--evidence', default='')
    s = sub.add_parser('smoke-gate')
    for k in ('--repo', '--commit', '--runs'):
        s.add_argument(k, required=True)
    s = sub.add_parser('redact-log')
    for k in ('--src', '--dst', '--seed', '--wordlist'):
        s.add_argument(k, required=True)
    a = p.parse_args()
    return {'prepare': cmd_prepare, 'check-apk': cmd_check_apk, 'run': cmd_run, 'verdict': cmd_verdict,
            'smoke-gate': cmd_smoke_gate, 'redact-log': cmd_redact_log}[a.cmd](a)


if __name__ == '__main__':
    sys.exit(main())
