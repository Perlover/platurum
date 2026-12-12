"""Named faults (plan v1 P4 + plan check E1, E8, E13, N4): one JSON file per fault in contrib/platurum/emulator/faults/.

A product fault (`layer` py or qml) names a file of the repository and replaces an OLD text that must occur exactly once
in that file at REF (else `stale fault <id>`) by a NEW text carrying the literal marker `PLATURUM-FAULT <id>`:
  - py: the marker must survive compilation (an assignment of a string constant does; a bare string statement or a
    constant in a condition does not — the compiled bytes are searched, not the source), because a build ships `.pyc';
  - qml: the marker is a comment (`/* … */` for a mid-line anchor).
A harness fault (`layer` harness) changes the harness's own run, never a product file: `allowlist_append` (a line added
to the run's copy of allowlist.txt), `typing` (how S4 types letters) or `close_app` (S7 leaves «Close Platurum?» open).
`expect_log` (BR-553 D10, any fault): the lines the app's own log is bound to gain under the fault — the core logs the very
refusal the fault provokes — as regular expressions, each ending in `$`; a traceback is named by `^traceback: <its final
line>$`. The detectors pass them over in `prove`, in the run under this fault alone, and the proof counts them; never an
allowlist entry, which would silence the line in the release's smoke too.
Faults are applied on an INSTALLED emulator build (emutest.device), never compiled into a build.
"""
import hashlib
import io
import json
import marshal
import os
import re
import subprocess
import tarfile
import zipfile

MARKER = 'PLATURUM-' + 'FAULT'
LAYERS = ('py', 'qml', 'harness')
FIELDS = ('id', 'layer', 'scenario', 'check', 'br', 'why')


class FaultError(Exception):
    exit_code = 2


class StaleFault(FaultError):
    exit_code = 4

    def __init__(self, fid, found):
        super().__init__(f'stale fault {fid}: its old text occurs {found} times at REF, expected exactly once')
        self.fid = fid
        self.found = found


def sha256(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def marker(fid: str) -> str:
    return f'{MARKER} {fid}'


def load(path: str) -> dict:
    with open(path, encoding='utf-8') as f:
        fault = json.load(f)
    for k in FIELDS:
        if not isinstance(fault.get(k), str) or not fault[k]:
            raise FaultError(f'{path}: field {k} missing')
    if fault['id'] != os.path.basename(path)[:-len('.json')]:
        raise FaultError(f'{path}: id {fault["id"]} is not the file name')
    if fault['layer'] not in LAYERS:
        raise FaultError(f'{path}: layer {fault["layer"]}')
    expect = fault.get('expect_log', [])
    if not isinstance(expect, list) or not all(isinstance(x, str) and len(x) > 1 and x.endswith('$') for x in expect):
        raise FaultError(f'{path}: expect_log must be a list of expressions, each ending in $')
    for x in expect:
        try:
            re.compile(x)
        except re.error as e:
            raise FaultError(f'{path}: expect_log {x!r}: {e}')
    if fault['layer'] == 'harness':
        h = fault.get('harness')
        if not isinstance(h, dict) or not h:
            raise FaultError(f'{path}: a harness fault needs its "harness" effect')
    else:
        for k in ('target', 'old', 'new'):
            if not isinstance(fault.get(k), str) or not fault[k]:
                raise FaultError(f'{path}: field {k} missing')
        if marker(fault['id']) not in fault['new']:
            raise FaultError(f'{path}: the new text does not carry "{marker(fault["id"])}"')
        want = '.py' if fault['layer'] == 'py' else '.qml'
        if not fault['target'].endswith(want):
            raise FaultError(f'{path}: a {fault["layer"]} fault must target a {want} file')
    return fault


def apply(source: str, fault: dict) -> str:
    n = source.count(fault['old'])
    if n != 1:
        raise StaleFault(fault['id'], n)
    out = source.replace(fault['old'], fault['new'])
    if fault['layer'] == 'py':
        check_compiled_marker(out, fault)
    return out


def check_compiled_marker(text: str, fault: dict):
    """E8: the marker must be in the COMPILED module (what a build would pack as .pyc)"""
    code = compile(text, fault['target'], 'exec')
    if marker(fault['id']).encode() not in marshal.dumps(code):
        raise FaultError(f'fault {fault["id"]}: its marker does not survive compilation '
                         f'(write it as an assignment of a string constant)')


def git_show(repo: str, ref: str, path: str) -> bytes:
    r = subprocess.run(['git', '-C', repo, 'show', f'{ref}:{path}'], capture_output=True, timeout=60)
    if r.returncode != 0:
        raise FaultError(f'{path} not found at {ref}')
    return r.stdout


def prepare(repo: str, ref: str, faults: list, out_dir: str) -> dict:
    """host side, before any emulator: every product fault's anchor checked on REF's file (E13), the faulted bytes
    written to out_dir/<id>/{original,faulted}; returns {id: meta}"""
    metas = {}
    for fault in faults:
        meta = {k: fault.get(k) for k in ('id', 'layer', 'scenario', 'check', 'br', 'target', 'harness', 'expect',
                                          'expect_log')}
        if fault['layer'] != 'harness':
            original = git_show(repo, ref, fault['target'])
            faulted = apply(original.decode('utf-8'), fault).encode('utf-8')
            d = os.path.join(out_dir, fault['id'])
            os.makedirs(d, exist_ok=True)
            with open(os.path.join(d, 'original'), 'wb') as f:
                f.write(original)
            with open(os.path.join(d, 'faulted'), 'wb') as f:
                f.write(faulted)
            meta.update(original_sha256=sha256(original), faulted_sha256=sha256(faulted))
        metas[fault['id']] = meta
    return metas


def private_tar(apk: str) -> tarfile.TarFile:
    with zipfile.ZipFile(apk) as z:
        data = z.read('assets/private.tar')
    return tarfile.open(fileobj=io.BytesIO(data), mode='r:*')


def tar_member(tar: tarfile.TarFile, path: str):
    for name in (path, './' + path):
        try:
            m = tar.getmember(name)
        except KeyError:
            continue
        return tar.extractfile(m).read()
    return None


def check_apk(apk: str, metas: dict) -> dict:
    """after the build or its reuse (E13): a qml target in the APK must be byte-equal to REF's file; records the
    sha256 the revert must restore (the qml file, or the .pyc a py overlay sits beside)"""
    tar = private_tar(apk)
    for fid, meta in metas.items():
        if meta['layer'] == 'qml':
            b = tar_member(tar, meta['target'])
            if b is None:
                raise FaultError(f'fault {fid}: {meta["target"]} is not packed in the APK')
            if sha256(b) != meta['original_sha256']:
                raise FaultError(f'fault {fid}: the APK\'s {meta["target"]} differs from REF\'s (harness error)')
            meta['packed_sha256'] = sha256(b)
        elif meta['layer'] == 'py':
            b = tar_member(tar, meta['target'] + 'c')
            if b is None:
                raise FaultError(f'fault {fid}: {meta["target"]}c is not packed in the APK')
            meta['packed_pyc_sha256'] = sha256(b)
            if tar_member(tar, meta['target']) is not None:
                raise FaultError(f'fault {fid}: the APK packs {meta["target"]} as source (expected .pyc only)')
    return metas
