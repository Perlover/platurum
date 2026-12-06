"""Platurum (BR-458): the launcher of the harness's runner (emutest). `python3 -I -B emu.py <command> …`

  prepare    host, before any queue or emulator: check every fault of the run on REF's own files (stale → exit 4)
  check-apk  host, after the build or its reuse: the APK's QML fault targets equal REF's (E13); the APK's sha256
  run        inside the emulator container (session.sh): the scenarios, `prove`, the verdict
  verdict    host: print a verdict and validate its form
  redact-log host, the session's cleanup: a log of the run copied to the evidence, redacted line by line (review round
             1 R3); no wordlist, no copy
"""
import argparse
import hashlib
import json
import os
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
    s = sub.add_parser('redact-log')
    for k in ('--src', '--dst', '--seed', '--wordlist'):
        s.add_argument(k, required=True)
    a = p.parse_args()
    return {'prepare': cmd_prepare, 'check-apk': cmd_check_apk, 'run': cmd_run, 'verdict': cmd_verdict,
            'redact-log': cmd_redact_log}[a.cmd](a)


if __name__ == '__main__':
    sys.exit(main())
