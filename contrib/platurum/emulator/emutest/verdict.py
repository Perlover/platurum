"""The verdict of a run: verdict.json (machine) and verdict.txt (a person), plus the proof record of `prove`.

The record hashes everything a proof depends on (plan check E7 = decision D5): the scenario file, each fault file, the
trees of emutest/ and testkit/, allowlist.txt, the stand (stand.sh + stand/, BR-459 plan v2 D11), the APK, the REF commit
and the image IDs — a change of any of them invalidates the proof. A record without `harness.stand` predates BR-459.
"""
import hashlib
import json
import os
import re

FORMAT = 2                 # BR-553: a smoke's verdict is a part of its run (`smoke`); 1: one session, judged as before
FORMATS = (1, 2)
STATUSES = ('green', 'red', 'error', 'skipped')
REQUIRED = ('format', 'target', 'run', 'ref', 'apk', 'images', 'harness', 'scenarios', 'result', 'exit')
COMMIT_MARK = re.compile(r'[0-9a-f]{40}(-dirty)?')
HARNESS_FIELDS = ('emutest', 'testkit', 'allowlist', 'stand', 'scenario_files', 'fault_files')


def file_hash(path: str) -> str:
    with open(path, 'rb') as f:
        return hashlib.sha256(f.read()).hexdigest()


def tree_hash(root: str) -> str:
    """sha256 over the sorted relative paths and contents of the files under root (no __pycache__)"""
    h = hashlib.sha256()
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d != '__pycache__')
        for name in sorted(filenames):
            if name.endswith('.pyc'):
                continue
            p = os.path.join(dirpath, name)
            h.update(os.path.relpath(p, root).encode() + b'\0')
            with open(p, 'rb') as f:
                h.update(f.read())
            h.update(b'\0')
    return h.hexdigest()


def stand_hash(emulator_dir: str) -> str:
    """the stand a proof ran on: stand.sh and the tree of stand/ (BR-459 D11 — BR-462 edits stand.sh)"""
    h = hashlib.sha256()
    h.update(file_hash(os.path.join(emulator_dir, 'stand.sh')).encode() + b'\0')
    h.update(tree_hash(os.path.join(emulator_dir, 'stand')).encode())
    return h.hexdigest()


def harness_record(emulator_dir: str, scenario_ids, fault_ids) -> dict:
    return {
        'emutest': tree_hash(os.path.join(emulator_dir, 'emutest')),
        'testkit': tree_hash(os.path.join(emulator_dir, 'testkit')),
        'allowlist': file_hash(os.path.join(emulator_dir, 'allowlist.txt')),
        'stand': stand_hash(emulator_dir),
        'scenario_files': {s: file_hash(os.path.join(emulator_dir, 'scenarios', f'{s.lower()}.py')) for s in scenario_ids},
        'fault_files': {f: file_hash(os.path.join(emulator_dir, 'faults', f'{f}.json')) for f in fault_ids},
    }


def overall(scenarios, proofs, errors) -> tuple:
    """(result, exit code): error 3 when the harness failed, red 1 when a scenario or a proof is red, else green 0"""
    if errors or any(s['status'] == 'error' for s in scenarios) or any(p.get('status') == 'error' for p in proofs):
        return 'error', 3
    if any(s['status'] == 'red' for s in scenarios) or any(p.get('status') != 'proven' for p in proofs):
        return 'red', 1
    return 'green', 0


def validate_2(v: dict) -> list:
    """what format 2 asks beyond format 1 (BR-553 D6): no field the parts of a run are compared by may be empty — two
    empty ones would be equal; a green scenario has a check that is not a diagnostic"""
    out = []
    if not COMMIT_MARK.fullmatch(str(v['harness'].get('commit') or '')):
        out.append('harness.commit missing')
    if not v['images'] or not all(v['images'].values()):
        out.append('images missing')
    if v['result'] == 'green' and not (v.get('device') or {}).get('sdk'):   # an error may come before the device is read
        out.append('device.sdk missing')
    for s in v['scenarios']:
        if s.get('status') == 'green' and not any(not c.get('diagnostic') for c in s.get('checks', [])):
            out.append(f'scenario {s.get("id")}: green without a check')
    if v['target'] == 'smoke':
        sm = v.get('smoke')
        ok = (isinstance(sm, dict) and isinstance(sm.get('run'), str) and bool(sm['run'])
              and type(sm.get('part')) is int and sm['part'] >= 1 and type(sm.get('only')) is bool
              and isinstance(sm.get('parts'), list) and bool(sm['parts'])
              and all(isinstance(p, list) and p and all(isinstance(x, str) for x in p) for p in sm['parts']))
        if not ok:
            out.append('smoke (run, part, parts, only) missing')
    return out


def validate(v: dict) -> list:
    """the problems of a verdict (empty: a well-formed one)"""
    problems = [f'missing {k}' for k in REQUIRED if k not in v]
    if problems:
        return problems
    if type(v['format']) is not int or v['format'] not in FORMATS:
        problems.append(f'format {v["format"]}')
    elif v['format'] == 2:
        problems += validate_2(v)
    for k in HARNESS_FIELDS:
        if k not in v['harness']:
            problems.append(f'harness.{k} missing')
    for k in ('sha256', 'path'):
        if not v['apk'].get(k):
            problems.append(f'apk.{k} missing')
    for s in v['scenarios']:
        if s.get('status') not in STATUSES:
            problems.append(f'scenario {s.get("id")}: status {s.get("status")}')
        for c in s.get('checks', []):
            if c.get('status') not in STATUSES:
                problems.append(f'{s.get("id")}/{c.get("id")}: status {c.get("status")}')
    if v['target'] == 'prove':
        for p in v.get('proofs', []):
            for k in ('fault', 'check', 'red', 'reverted', 'green_after', 'status'):
                if k not in p:
                    problems.append(f'proof {p.get("fault")}: {k} missing')
    return problems


def text(v: dict) -> str:
    out = [f'emulator verdict: {v["result"].upper()} (exit {v["exit"]}) — target {v["target"]}, run {v["run"]}',
           f'REF {v["ref"]}  APK {os.path.basename(v["apk"]["path"])} sha256 {v["apk"]["sha256"]}']
    prev = v['apk'].get('previous')
    if prev:
        out.append(f'previous release {prev.get("ref")} ({prev.get("version_name")}) APK {prev.get("apk")} sha256 '
                   f'{prev.get("sha256")}')
    for e in v.get('errors', []):
        out.append(f'HARNESS ERROR: {e}')
    for s in v['scenarios']:
        # a retry is the scenario's (runner.smoke writes `retried` and `first_messages` on the scenario's entry)
        retry = ('  (retried once; first: ' + '; '.join(s.get('first_messages') or []) + ')') if s.get('retried') else ''
        out.append(f'{s["id"]}: {s["status"]}{retry}' + (f'  ({s["note"]})' if s.get('note') else ''))
        for c in s.get('checks', []):
            tag = ' [diagnostic]' if c.get('diagnostic') else ''
            msg = f' — {c["message"]}' if c.get('message') else ''
            ev = f'  evidence: {c["evidence"]}' if c.get('evidence') else ''
            out.append(f'  {c["id"]}: {c["status"]}{tag}{msg}{ev}')
        for d in s.get('detectors', []):
            out.append(f'  detector {d["kind"]}: {d["line"][:200]}')
    for p in v.get('proofs', []):
        out.append(f'proof {p["fault"]} -> {p["check"]}: {p["status"]}; red: {p["red"].get("status")} '
                   f'«{p["red"].get("message", "")}»; reverted sha ok: {p["reverted"].get("sha_ok")}; '
                   f'green after: {p["green_after"]}')
    return '\n'.join(out) + '\n'


def write(v: dict, evidence_dir: str):
    with open(os.path.join(evidence_dir, 'verdict.json'), 'w', encoding='utf-8') as f:
        json.dump(v, f, indent=1, sort_keys=True)
    with open(os.path.join(evidence_dir, 'verdict.txt'), 'w', encoding='utf-8') as f:
        f.write(text(v))
