"""Platurum (BR-458): the launcher of the harness's runner (emutest). `python3 -I -B emu.py <command> …`

  sessions   host, before anything else: the division of the run's scenarios into sessions (sessions.txt), one line per
             session; a scenario in no session, in two, or unknown is refused (exit 2)
  snapshot   host, before any queue: the copy of this directory the run executes, and the commit it is (BR-553)
  prepare    host, before any queue or emulator: check every fault of the run on REF's own files (stale → exit 4)
  check-apk  host, after the build or its reuse: the APK's QML fault targets equal REF's (E13); the APK's sha256
  previous   host, run.sh: the commit of the previous release this part installs before REF (BR-644), or nothing
  check-previous host, run.sh: the previous release's APK against REF's (BR-644): the same package, debug key, probe and
             directory, a versionCode not above REF's; its name, sha256, versions and the packed version.pyc of both into run.json
  run        inside the emulator container (session.sh): the scenarios, `prove`, the verdict
  verdict    host: print a verdict (or the parts of a smoke's run) and validate its form
  smoke-result host, the end of `make smoke`: the run's parts judged together (smoke.txt, exit 0 only when all are green)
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
import shutil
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


# ---------- the sessions of a run (BR-553) ----------
EMULATOR_DIR = 'contrib/platurum/emulator'
SCENARIOS_DIR = EMULATOR_DIR + '/scenarios'


class Refused(Exception):
    """the run is refused before any queue (exit 2)"""


def ids_of_files(names) -> list:
    """the ids of the scenario files s<n>.py among `names`, in number order"""
    nums = sorted(int(m.group(1)) for m in (re.fullmatch(r's([1-9][0-9]*)\.py', n) for n in names) if m)
    return [f'S{n}' for n in nums]


def read_sessions(here: str) -> list:
    """sessions.txt as lists of ids; Refused unless every scenarios/s<n>.py stands in it exactly once, every id has its
    file, and a line is in number order"""
    known = ids_of_files(os.listdir(os.path.join(here, 'scenarios')))
    with open(os.path.join(here, 'sessions.txt'), encoding='utf-8') as f:
        parts = [l.split() for l in f if l.strip() and not l.lstrip().startswith('#')]
    listed = [s for part in parts for s in part]
    bad = [f'{s} has no scenarios/{s.lower()}.py' for s in dict.fromkeys(listed) if s not in known]
    bad += [f'{s} stands in no session' for s in known if s not in listed]
    bad += [f'{s} stands {listed.count(s)} times' for s in known if listed.count(s) > 1]
    if not bad:
        bad += [f'«{" ".join(part)}» is not in number order' for part in parts
                if [int(s[1:]) for s in part] != sorted(int(s[1:]) for s in part)]
    if bad:
        raise Refused('sessions.txt: ' + '; '.join(bad))
    return parts


def divide(parts: list, only: str) -> list:
    """the sessions of a run: all of them, or (ONLY=) each one narrowed to the ids `only` names, the empty ones dropped"""
    if not only:
        return parts
    want = [t for t in re.split(r'[,\s]+', only) if t]
    known = [s for part in parts for s in part]
    if not want:
        raise Refused(f'ONLY={only!r} names no scenario')
    for s in want:
        if s not in known:
            raise Refused(f"unknown scenario '{s}' (known: {' '.join(sorted(known, key=lambda x: int(x[1:])))})")
    return [p for p in ([s for s in part if s in want] for part in parts) if p]


def cmd_sessions(a):
    try:
        parts = divide(read_sessions(HERE), a.only)
    except Refused as e:
        print(f'emulator: REFUSED: {e}', file=sys.stderr)
        return 2
    for part in parts:
        print(' '.join(part))
    return 0


# ---------- what a run executes (BR-553 D3 + edits F1, F3): a copy of this directory, taken before any queue ----------

def git_out(repo: str, *args) -> bytes:
    r = subprocess.run(['git', '-C', repo, *args], capture_output=True, timeout=60)
    if r.returncode != 0:
        raise Refused(f'git {" ".join(args)[:80]} failed ({r.returncode}): {r.stderr.decode(errors="replace").strip()[:200]}')
    return r.stdout


def committed_files(repo: str, commit: str) -> dict:
    """{path under the harness's directory: git blob id} at `commit` ({}: the commit has no harness)"""
    out = {}
    for rec in git_out(repo, 'ls-tree', '-r', '-z', '--full-tree', commit, '--', EMULATOR_DIR + '/').split(b'\0'):
        if rec:
            meta, path = rec.split(b'\t', 1)
            out[path.decode()[len(EMULATOR_DIR) + 1:]] = meta.split()[2].decode()
    return out


def copied_files(root: str) -> dict:
    """{path: git blob id of its bytes} of every file under `root`; a thing that is no regular file has the id '?'"""
    out = {}
    for dirpath, dirnames, names in os.walk(root):
        for n in names + [d for d in dirnames if os.path.islink(os.path.join(dirpath, d))]:
            p = os.path.join(dirpath, n)
            rel = os.path.relpath(p, root)
            if os.path.islink(p) or not os.path.isfile(p):
                out[rel] = '?'
                continue
            with open(p, 'rb') as f:
                body = f.read()
            out[rel] = hashlib.sha1(b'blob %d\0' % len(body) + body).hexdigest()
    return out


def harness_mark(copy: str, repo: str, ref: str) -> str:
    """the commit whose harness directory the copy equals byte for byte: HEAD's, else REF's, else `<HEAD>-dirty`. A
    file beyond the commit's, an ignored one too, is a difference"""
    head = git_out(repo, 'rev-parse', '--verify', 'HEAD^{commit}').decode().strip()
    got = copied_files(copy)
    for commit in (head, ref):
        if got == committed_files(repo, commit):
            return commit
    return head + '-dirty'


def cmd_snapshot(a):
    try:
        shutil.copytree(a.src, a.out, symlinks=True, ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
        print(harness_mark(a.out, a.repo, a.ref))
    except (Refused, OSError, shutil.Error) as e:
        print(f'emulator: REFUSED: {e}', file=sys.stderr)
        return 2
    return 0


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
    run = {'ref': a.ref, 'target': a.target, 'scenarios': a.scenarios, 'harness_commit': a.harness_commit}
    try:
        prev = previous_of(a.repo, [load_scenario(sid) for sid in a.scenarios], a.previous)
    except Refused as e:
        print(f'emulator: REFUSED: {e}', file=sys.stderr)
        with open(os.path.join(a.evidence, 'refused.txt'), 'w') as f:
            f.write(str(e) + '\n')
        return 2
    if prev:
        run['previous'] = prev
    if a.target == 'smoke':
        run['smoke'] = {'run': a.run, 'part': a.part, 'parts': [p.split() for p in a.parts.split(';')], 'only': a.only}
    with open(os.path.join(os.path.dirname(a.out), 'run.json'), 'w') as f:
        json.dump(run, f)
    print(f'emulator: faults checked on {a.ref[:9]}: {", ".join(metas) or "none"}')
    return 0


def previous_of(repo: str, scenarios, given: str):
    """BR-644: {'ref', 'commit'} of the previous release a scenario of the part installs before REF (its
    PREVIOUS_RELEASE, or `given` — `make … PREVIOUS=<ref>`); None when no scenario of the part does. Refused: an unknown
    ref, or two scenarios of one part naming different releases"""
    refs = sorted({given or s.PREVIOUS_RELEASE for s in scenarios if getattr(s, 'PREVIOUS_RELEASE', None)})
    if not refs:
        return None
    if len(refs) > 1:
        raise Refused(f'the scenarios of one session name different previous releases: {refs}')
    try:
        commit = git_out(repo, 'rev-parse', '--verify', '--quiet', refs[0] + '^{commit}').decode().strip()
    except Refused:
        raise Refused(f'the previous release {refs[0]!r} is no commit of this repository')
    return {'ref': refs[0], 'commit': commit}


def cmd_previous(a):
    r = json.load(open(os.path.join(a.work, 'run.json')))
    print((r.get('previous') or {}).get('commit', ''))
    return 0


def build_record(apk: str) -> dict:
    """what build-test-apk.sh recorded beside an APK (<apk>.txt): the package, versions, the certificate, the probe"""
    out = {}
    with open(apk[:-len('.apk')] + '.txt', encoding='utf-8') as f:
        for line in f:
            m = re.match(r"^package: name='([^']+)' versionCode='(\d+)' versionName='([^']+)'", line)
            if m and 'package' not in out:
                out.update(package=m.group(1), version_code=int(m.group(2)), version_name=m.group(3))
            m = re.match(r'^apk cert sha256: ([0-9a-f]{64})$', line.strip())
            if m:
                out['cert'] = m.group(1)
            m = re.match(r'^(emulator: .*)$', line.strip())
            if m:
                out['probe'] = m.group(1)
            m = re.match(r'^ref: .*  commit: ([0-9a-f]{40})  ', line)
            if m:
                out['commit'] = m.group(1)
    return out


def previous_problems(old: dict, new: dict, old_apk: str, new_apk: str, commit: str) -> list:
    """why the previous APK cannot be installed and updated by REF's in a session (empty: it can)"""
    bad = []
    for k in ('package', 'version_code', 'version_name', 'cert', 'probe', 'commit'):
        if not old.get(k) or not new.get(k):
            bad.append(f'{k} missing in a build record')
    if bad:
        return bad
    if old['commit'] != commit:
        bad.append(f'the APK is of {old["commit"][:9]}, not of the previous release {commit[:9]}')
    if old['package'] != new['package']:
        bad.append(f'package {old["package"]} vs REF\'s {new["package"]}')
    if old['cert'] != new['cert']:
        bad.append('another signing key than REF\'s APK: `adb install -r` would refuse the update')
    # Android refuses only a LOWER versionCode (INSTALL_FAILED_VERSION_DOWNGRADE); an equal one is an update: a test build's
    # versionCode follows ELECTRUM_VERSION (get_apk_versioncode.py), which two releases of the fork may share (1.3.1, 1.4.0)
    if old['version_code'] > new['version_code']:
        bad.append(f'versionCode {old["version_code"]} above REF\'s {new["version_code"]}: `adb install -r` would refuse a '
                   f'downgrade')
    if old['probe'] != new['probe'] or not old['probe'].startswith('emulator: yes'):
        bad.append(f'another probe: «{old["probe"]}» vs REF\'s «{new["probe"]}»')
    if os.path.dirname(os.path.abspath(old_apk)) != os.path.dirname(os.path.abspath(new_apk)):
        bad.append('not in the directory of REF\'s APK (the session mounts that one)')
    return bad


def cmd_check_previous(a):
    from emutest import faults
    from emutest.update import VERSION_PYC
    run_path = os.path.join(a.work, 'run.json')
    r = json.load(open(run_path))
    old, new = build_record(a.apk), build_record(a.ref_apk)
    bad = previous_problems(old, new, a.apk, a.ref_apk, r['previous']['commit'])
    if bad:
        print('emulator: harness error: the previous release\'s APK: ' + '; '.join(bad), file=sys.stderr)
        return 3
    pyc = {}
    for k, apk in (('version_pyc', a.apk), ('ref_version_pyc', a.ref_apk)):
        b = faults.tar_member(faults.private_tar(apk), VERSION_PYC)
        if b is None:
            print(f'emulator: harness error: {VERSION_PYC} is not packed in {apk}', file=sys.stderr)
            return 3
        pyc[k] = faults.sha256(b)
    if pyc['version_pyc'] == pyc['ref_version_pyc']:
        print(f'emulator: harness error: the two APKs pack the same {VERSION_PYC}', file=sys.stderr)
        return 3
    r['previous'].update(apk=os.path.basename(a.apk), sha256=hashlib.sha256(open(a.apk, 'rb').read()).hexdigest(),
                         version_name=old['version_name'], version_code=old['version_code'],
                         ref_version_name=new['version_name'], ref_version_code=new['version_code'], **pyc)
    json.dump(r, open(run_path, 'w'))
    print(f'emulator: the previous release {r["previous"]["ref"]} ({old["version_name"]}, versionCode '
          f'{old["version_code"]}) under REF ({new["version_name"]}, {new["version_code"]}): {os.path.basename(a.apk)}')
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
    a.smoke = r.get('smoke')
    a.previous = r.get('previous')
    a.emu_image = env.get('EMU_IMAGE')
    a.stand_image = env.get('STAND_IMAGE')
    return runner.run(a)


def cmd_verdict(a):
    from emutest import verdict
    if not a.evidence:
        print('emulator: EVIDENCE=<dir> is required', file=sys.stderr)
        return 2
    if part_names(a.evidence):
        return show_run(a.evidence)
    v = json.load(open(os.path.join(a.evidence, 'verdict.json')))
    sys.stdout.write(verdict.text(v))
    problems = verdict.validate(v)
    for p in problems:
        print(f'verdict malformed: {p}', file=sys.stderr)
    return 2 if problems else v['exit']


# ---------- the release gate (BR-534) ----------
# The release command (contrib/platurum/release/release-tag.sh) builds nothing unless this accepts the tag's commit.
# Not in emutest/: a change here leaves `harness.emutest` (the tree hash every proof records) as it was.

def scenarios_at(repo, commit):
    """the scenario ids of the harness at `commit` (its scenarios/s<n>.py, in number order); [] without one"""
    r = subprocess.run(['git', '-C', repo, 'ls-tree', '--name-only', f'{commit}:{SCENARIOS_DIR}'],
                       capture_output=True, text=True)
    if r.returncode != 0:
        return []
    return ids_of_files(r.stdout.split())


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
    if v['format'] != 1 and v['target'] == 'smoke':   # BR-553: a session of a smoke counts only inside its run
        return [f'format {v["format"]}: a part of a smoke outside its run']
    out = []
    if v['result'] != 'green' or v['exit'] != 0:
        out.append(f'result {v["result"]} (exit {v["exit"]})')
    # the harness's mark `<HEAD>-dirty`: such a run ran edited tests, not the ones of any commit. A clean run from
    # another checkout's HEAD stays a run of committed tests (harness.commit is not required to be the ref).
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


# A smoke of several sessions (BR-553): `<run dir>/part-<k>/verdict.json`, format 2. The parts are judged together; there is
# no merged verdict (a second place where a red could turn green).
SAME_HARNESS = ('emutest', 'testkit', 'allowlist', 'stand', 'commit')


def part_names(d) -> list:
    """the entries of a run's dir that begin with `part-`"""
    return sorted(n for n in os.listdir(d) if n.startswith('part-')) if os.path.isdir(d) else []


def load_part(d, name):
    """(verdict, reason): one of them None"""
    path = os.path.join(d, name, 'verdict.json')
    if not os.path.isfile(path):
        return None, 'no verdict.json (an interrupted run)'
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f), None
    except (OSError, ValueError) as e:
        return None, f'verdict.json unreadable ({type(e).__name__})'


def part_reasons(v, number) -> list:
    """why the verdict `v` is not the green part `number` of a smoke"""
    from emutest import verdict
    try:
        problems = verdict.validate(v)
    except Exception as e:
        return [f'not a verdict of this harness ({type(e).__name__})']
    if problems:
        return ['rejected by emu.py verdict: ' + '; '.join(problems)]
    if v['target'] != 'smoke':
        return [f'target {v["target"]}, not smoke']
    if v['format'] == 1:
        return ['format 1: not a part of a run']
    out = []
    if v['result'] != 'green' or v['exit'] != 0:
        out.append(f'result {v["result"]} (exit {v["exit"]})')
    sm = v['smoke']
    if sm['part'] != number:
        out.append(f'it is part {sm["part"]} of its run')
    ran = [s.get('id') for s in v['scenarios']]
    if sm['part'] > len(sm['parts']) or ran != sm['parts'][sm['part'] - 1]:
        out.append(f'ran {" ".join(map(str, ran)) or "nothing"}, not its session of the division')
    not_green = [f'{s.get("id")} {s.get("status")}' for s in v['scenarios'] if s.get('status') != 'green']
    if not_green:
        out.append('not green: ' + ', '.join(not_green))
    return out


def run_reasons(d) -> list:
    """why the parts in the run's dir `d` are not one green smoke of its own division ([]: they are)"""
    out, parts = [], {}
    if os.path.exists(os.path.join(d, 'verdict.json')):
        out.append('a verdict.json beside the parts')
    for name in part_names(d):
        m = re.fullmatch(r'part-([1-9][0-9]*)', name)
        if not m:
            out.append(f'{name}: not a part')
            continue
        v, why = load_part(d, name)
        reasons = [why] if why else part_reasons(v, int(m.group(1)))
        out += [f'{name}: {r}' for r in reasons]
        if not why and not any(r.startswith(('not a verdict', 'rejected by', 'target ', 'format ')) for r in reasons):
            parts[int(m.group(1))] = v
        else:
            parts[int(m.group(1))] = None
    read = [v for v in parts.values() if v is not None]
    if not read:
        return out or ['no part']
    keys = {'the run': lambda v: v['smoke']['run'], 'the division': lambda v: v['smoke']['parts'],
            'ONLY=': lambda v: v['smoke']['only'], 'ref': lambda v: v['ref'], 'the APK': lambda v: v['apk']['sha256'],
            'the images': lambda v: v['images'], 'the Android version': lambda v: (v.get('device') or {}).get('sdk')}
    keys.update({f'harness.{k}': (lambda v, k=k: v['harness'].get(k)) for k in SAME_HARNESS})
    for what, get in keys.items():
        # a part that never reached its device has no Android version: it is not green, which is said above
        values = {json.dumps(get(v), sort_keys=True) for v in read
                  if not (what == 'the Android version' and v['result'] != 'green')}
        if len(values) > 1:
            out.append(f'its parts differ in {what}')
    n = max(len(v['smoke']['parts']) for v in read)
    out += [f'part-{k} of {n} is missing' for k in range(1, n + 1) if k not in parts]
    out += [f'part-{k}: the run has {n} part(s)' for k in sorted(parts) if k > n]
    return out


def run_refs(d) -> list:
    return [v.get('ref') for v, _why in (load_part(d, n) for n in part_names(d)) if isinstance(v, dict)]


def run_gate_reasons(d, commit, ids) -> list:
    """why the run in `d` is not a green smoke of `commit` covering `ids`, run by a committed harness, whole"""
    out = run_reasons(d)
    vs = [v for v, _why in (load_part(d, n) for n in part_names(d)) if isinstance(v, dict)]
    foreign = sorted({repr(v.get('ref')) for v in vs if v.get('ref') != commit})
    if foreign:
        out.append(f'its ref is {", ".join(foreign)}, not {commit}')
    marks = [v['harness'].get('commit') for v in vs if isinstance(v.get('harness'), dict)]
    dirty = sorted({m for m in marks if isinstance(m, str) and m.endswith('-dirty')})
    if dirty:
        out.append(f'harness of no commit ({", ".join(dirty)})')
    if any(isinstance(v.get('smoke'), dict) and v['smoke'].get('only') for v in vs):
        out.append('a smoke narrowed by ONLY=')
    # what RAN, never what the division promised
    ran = {s.get('id') for v in vs if isinstance(v.get('scenarios'), list) for s in v['scenarios'] if isinstance(s, dict)}
    missing = [s for s in ids if s not in ran]
    if missing:
        out.append(f'{span(missing)} not run')
    return out


def show_run(d) -> int:
    """a smoke's run: every part's verdict, then the run's; exit 0 only for a whole green one"""
    from emutest import verdict
    for name in part_names(d):
        v, why = load_part(d, name)
        print(f'--- {name}')
        try:
            print(f'{name}: {why}' if why else verdict.text(v), end='\n' if why else '')
        except Exception as e:
            print(f'{name}: not a verdict of this harness ({type(e).__name__})')
    reasons = run_reasons(d)
    print('--- the run: ' + ('every part green' if not reasons else 'NOT green'))
    for r in reasons:
        print(f'  {r}')
    return 1 if reasons else 0


def cmd_smoke_result(a):
    """smoke.txt for a person: the sessions with their minutes, and whether the parts are one green run (the same
    run_reasons the release gate uses); exit 0 only then"""
    lines = []
    for name in part_names(a.evidence):
        v, why = load_part(a.evidence, name)
        sec = os.path.join(a.evidence, name, 'session-seconds.txt')
        took = f'{int(open(sec).read()) / 60:.1f} min' if os.path.isfile(sec) else 'no session'
        ran = why or ' '.join(f'{s["id"]} {s["status"]}' for s in v['scenarios']) or 'no scenario'
        lines.append(f'{name}: {took}; {ran}')
    reasons = run_reasons(a.evidence)
    vs = [v for v, _w in (load_part(a.evidence, n) for n in part_names(a.evidence)) if isinstance(v, dict)]
    lines.append('smoke: ' + ('GREEN, every part' if not reasons else 'NOT GREEN: ' + '; '.join(reasons)))
    if any((v.get('smoke') or {}).get('only') for v in vs) or any(
            str((v.get('harness') or {}).get('commit')).endswith('-dirty') for v in vs):
        lines.append('not a smoke the release gate takes (ONLY=, or a harness of no commit)')
    body = '\n'.join(lines) + '\n'
    with open(os.path.join(a.evidence, 'smoke.txt'), 'w', encoding='utf-8') as f:
        f.write(body)
    sys.stdout.write(body)
    return 1 if reasons else 0


def smoke_gate(runs, commit, scenario_ids):
    """(accepted, rejected) over the evidence dirs in `runs`: accepted — the names of the dirs holding a green smoke of
    `commit` (the FULL sha) covering every id of scenario_ids, its harness unmodified (smoke_reasons), in name order;
    rejected — (name, reason) of every other
    dir of this commit: a verdict.json whose ref is `commit`, or a dir named `<commit[:9]>-...` without such a verdict.
    The verdicts of other commits count for nothing. A dir with parts (BR-553) is judged as one run (run_gate_reasons)."""
    accepted, rejected = [], []
    for name in sorted(os.listdir(runs)) if os.path.isdir(runs) else []:
        ours = name.startswith(commit[:9] + '-')
        d = os.path.join(runs, name)
        path = os.path.join(d, 'verdict.json')
        if part_names(d):
            if not ours and commit not in run_refs(d):
                continue
            reasons = run_gate_reasons(d, commit, scenario_ids)
            if reasons:
                rejected.append((name, '; '.join(reasons)))
            else:
                accepted.append(name)
            continue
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
    s = sub.add_parser('sessions')
    s.add_argument('--only', default='')
    s = sub.add_parser('snapshot')
    for k in ('--src', '--repo', '--ref', '--out'):
        s.add_argument(k, required=True)
    s = sub.add_parser('prepare')
    s.add_argument('--repo', required=True)
    s.add_argument('--ref', required=True)
    s.add_argument('--target', choices=('smoke', 'prove'), required=True)
    s.add_argument('--scenarios', nargs='+', required=True)
    s.add_argument('--out', required=True)
    s.add_argument('--evidence', required=True)
    s.add_argument('--harness-commit', required=True)
    s.add_argument('--run', default='')          # smoke: the run's id, this part's number, the division (`;` between)
    s.add_argument('--part', type=int, default=0)
    s.add_argument('--parts', default='')
    s.add_argument('--only', action='store_true')
    s.add_argument('--previous', default='')
    s = sub.add_parser('previous')
    s.add_argument('--work', required=True)
    s = sub.add_parser('check-previous')
    for k in ('--work', '--apk', '--ref-apk'):
        s.add_argument(k, required=True)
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
    s = sub.add_parser('smoke-result')
    s.add_argument('--evidence', required=True)
    s = sub.add_parser('smoke-gate')
    for k in ('--repo', '--commit', '--runs'):
        s.add_argument(k, required=True)
    s = sub.add_parser('redact-log')
    for k in ('--src', '--dst', '--seed', '--wordlist'):
        s.add_argument(k, required=True)
    a = p.parse_args()
    return {'sessions': cmd_sessions, 'snapshot': cmd_snapshot, 'smoke-result': cmd_smoke_result, 'prepare': cmd_prepare, 'check-apk': cmd_check_apk,
            'previous': cmd_previous, 'check-previous': cmd_check_previous, 'run': cmd_run, 'verdict': cmd_verdict,
            'smoke-gate': cmd_smoke_gate, 'redact-log': cmd_redact_log}[a.cmd](a)


if __name__ == '__main__':
    sys.exit(main())
