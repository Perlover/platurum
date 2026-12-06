"""Platurum (BR-460, track emu-image): the emulator image's recipe and the Android version of a run, on the desktop.

Behaviour (the harness's own scripts run; no emulator, no network):
- TestApiRefusedBeforeTheQueue: the REAL Makefile, api.sh and images.env in a copy of the harness whose entry.sh is a
  stand-in recording its call — `make smoke|prove API=<level>`: a known level (and none) reaches entry.sh with
  PLATURUM_EMU_API set; an unknown one is refused by make, and entry.sh (the queue's door) is never called.
- TestSessionMakesTheAvdOfTheApi: the REAL session.sh with a stand-in docker that records its calls and fails the boot
  step: the emulator container gets the system image of the run's API (brief item 2: API 34 the default, API 35 on
  request); an unknown PLATURUM_EMU_API is refused before any container.
- TestUnpackRefusesAnotherPackage: the REAL image/unpack.sh (the recipe's step that turns a downloaded archive into an
  SDK package) on synthetic archives: the pinned sha256 and revision pass; another revision or other bytes fail with
  the reason, and leave nothing usable behind for the build (the build stops at the failing step).
Linters (they read files as TEXT — labelled each):
- TestRecipePinsLinter: Dockerfile.emu pins the base by digest, every download by url, size and sha1, every unpacked
  archive by sha256 and revision; the packages are exactly the ones brief item 2 names; only download steps may use the
  network; images.env pins an image by a full ID other than the recipe-less one, and the system images of API 34 and 35.
"""
import hashlib
import io
import os
import re
import shutil
import subprocess
import tempfile
import unittest
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EMU = os.path.join(ROOT, 'contrib', 'platurum', 'emulator')

SYS34 = 'system-images/android-34/google_apis/x86_64'
SYS35 = 'system-images/android-35/google_apis/x86_64'
REFUSED_API = "emulator: REFUSED: API must be one of: 34 35 (images.env), got '{}'"


class TestApiRefusedBeforeTheQueue(unittest.TestCase):
    """behaviour: the real Makefile + api.sh + images.env; entry.sh is a stand-in that records it was called"""

    def make(self, target, api):
        with tempfile.TemporaryDirectory() as tmp:
            for n in ('Makefile', 'api.sh', 'images.env'):
                shutil.copy(os.path.join(EMU, n), os.path.join(tmp, n))
            calls = os.path.join(tmp, 'entry.calls')
            with open(os.path.join(tmp, 'entry.sh'), 'w') as f:
                f.write(f'printf "%s|%s\\n" "$*" "${{PLATURUM_EMU_API-unset}}" >> {calls}\n')
            args = ['make', '-s', '-C', tmp, target, 'REF=cafe', 'ONLY=S1']
            if api is not None:
                args.append(f'API={api}')
            r = subprocess.run(args, capture_output=True, text=True, timeout=60)
            entry = open(calls).read().split('\n')[:-1] if os.path.exists(calls) else []
            refused = [l for l in r.stderr.split('\n') if 'REFUSED' in l]
            return r.returncode != 0, entry, refused

    def test_a_known_level_reaches_entry_with_its_value(self):
        got = {f'{t} API={a}': self.make(t, a) for t in ('smoke', 'prove') for a in (None, '34', '35')}
        self.assertEqual({
            'smoke API=None': (False, ['smoke cafe S1|34'], []),
            'smoke API=34': (False, ['smoke cafe S1|34'], []),
            'smoke API=35': (False, ['smoke cafe S1|35'], []),
            'prove API=None': (False, ['prove cafe S1|34'], []),
            'prove API=34': (False, ['prove cafe S1|34'], []),
            'prove API=35': (False, ['prove cafe S1|35'], []),
        }, got)

    def test_an_unknown_level_never_reaches_the_queue(self):
        got = {f'{t} API={a}': self.make(t, a) for t in ('smoke', 'prove') for a in ('36', '33', 'abc', '35x', '34 35')}
        self.assertEqual({f'{t} API={a}': (True, [], [REFUSED_API.format(a)])
                          for t in ('smoke', 'prove') for a in ('36', '33', 'abc', '35x', '34 35')}, got)


_DOCKER = r'''#!/bin/bash
# a stand-in docker: every call logged one per line; the boot step (the first exec) fails, so the session stops there
printf '%s\n' "$*" >> "$CALLS"
case "$1" in
    run) echo cid ;;
    exec) exit 1 ;;
    *) exit 0 ;;
esac
'''


class TestSessionMakesTheAvdOfTheApi(unittest.TestCase):
    """behaviour: the real session.sh; docker is a stand-in that logs its calls and fails the boot exec"""

    def session(self, api):
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, 'bin'))
            with open(os.path.join(tmp, 'bin', 'docker'), 'w') as f:
                f.write(_DOCKER)
            os.chmod(os.path.join(tmp, 'bin', 'docker'), 0o755)
            w = os.path.join(tmp, 'pemu-cell')
            os.makedirs(w)
            ev = os.path.join(tmp, 'evidence')
            os.makedirs(ev)
            env = {k: v for k, v in os.environ.items() if k != 'PLATURUM_EMU_API'}
            env.update({'PATH': os.path.join(tmp, 'bin') + os.pathsep + os.environ['PATH'], 'HOME': tmp,
                        'CALLS': os.path.join(tmp, 'calls.log')})
            if api is not None:
                env['PLATURUM_EMU_API'] = api
            r = subprocess.run(['bash', os.path.join(EMU, 'session.sh'), 'cell', w, os.path.join(tmp, 'x.apk'), ev,
                                '--target', 'smoke', '--scenarios', 'S1'],
                               capture_output=True, text=True, timeout=60, env=env, stdin=subprocess.DEVNULL)
            calls = open(env['CALLS']).read().split('\n') if os.path.exists(env['CALLS']) else []
            runs = [c for c in calls if c.startswith('run ')]
            given = [re.findall(r'-e (EMU_SYSTEM_IMAGE|EMU_API)=(\S+)', c) for c in runs]
            refused = [l for l in r.stderr.split('\n') if 'REFUSED' in l]
            return r.returncode, given, refused

    def test_the_default_is_api_34(self):
        self.assertEqual((1, [[('EMU_SYSTEM_IMAGE', SYS34), ('EMU_API', '34')]], []), self.session(None))

    def test_api_34_and_35_on_request(self):
        self.assertEqual({'34': (1, [[('EMU_SYSTEM_IMAGE', SYS34), ('EMU_API', '34')]], []),
                          '35': (1, [[('EMU_SYSTEM_IMAGE', SYS35), ('EMU_API', '35')]], [])},
                         {a: self.session(a) for a in ('34', '35')})

    def test_an_unknown_level_starts_no_container(self):
        self.assertEqual({a: (2, [], [REFUSED_API.format(a)]) for a in ('36', 'x')},
                         {a: self.session(a) for a in ('36', 'x')})


_UNZIP = r'''#!/usr/bin/env python3
# a stand-in unzip (the test image has none): unzip -q <archive> -d <dir>
import sys, zipfile
a = sys.argv[1:]
zipfile.ZipFile(a[a.index('-q') + 1]).extractall(a[a.index('-d') + 1])
'''


class TestUnpackRefusesAnotherPackage(unittest.TestCase):
    """behaviour: the real image/unpack.sh, with PLATURUM_DL / PLATURUM_SDK pointed at the cell's directories"""

    def archive(self, top, revision):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w') as z:
            z.writestr(f'{top}/source.properties', f'Pkg.Desc=System Image x86_64 with Google APIs.\nPkg.Revision={revision}\n')
            z.writestr(f'{top}/system.img', 'not an image')
        return buf.getvalue()

    def unpack(self, data, pin_sha256, pin_revision):
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, 'bin'))
            with open(os.path.join(tmp, 'bin', 'unzip'), 'w') as f:
                f.write(_UNZIP)
            os.chmod(os.path.join(tmp, 'bin', 'unzip'), 0o755)
            dl, sdk = os.path.join(tmp, 'dl'), os.path.join(tmp, 'sdk')
            os.makedirs(dl)
            with open(os.path.join(dl, 'x86_64-35_r09.zip'), 'wb') as f:
                f.write(data)
            r = subprocess.run(['sh', os.path.join(EMU, 'image', 'unpack.sh'), 'x86_64-35_r09.zip', pin_sha256,
                                'system-images;android-35;google_apis;x86_64', pin_revision],
                               capture_output=True, text=True, timeout=60,
                               env={**os.environ, 'PATH': os.path.join(tmp, 'bin') + os.pathsep + os.environ['PATH'],
                                    'PLATURUM_DL': dl, 'PLATURUM_SDK': sdk, 'TMPDIR': tmp})
            props = os.path.join(sdk, SYS35, 'source.properties')
            return r.returncode, r.stdout.strip(), r.stderr.strip(), os.path.exists(props)

    def test_the_pinned_archive_and_revision_pass(self):
        data = self.archive('x86_64', '9')
        sha = hashlib.sha256(data).hexdigest()
        self.assertEqual((0, f'sdk package system-images;android-35;google_apis;x86_64 revision 9 sha256 {sha}', '', True),
                         self.unpack(data, sha, '9'))

    def test_another_revision_fails_loudly(self):
        data = self.archive('x86_64', '10')
        self.assertEqual((1, '', "unpack: system-images;android-35;google_apis;x86_64 in x86_64-35_r09.zip is revision "
                                 "'10', the recipe pins '9'"),
                         self.unpack(data, hashlib.sha256(data).hexdigest(), '9')[:3])

    def test_other_bytes_fail_before_anything_is_unpacked(self):
        data = self.archive('x86_64', '9')
        pinned = hashlib.sha256(b'the bytes the recipe was written for').hexdigest()
        got = self.unpack(data, pinned, '9')
        self.assertEqual((1, '', False), (got[0], got[1], got[3]))
        self.assertTrue(got[2].startswith(f'unpack: ') and got[2].endswith(
            f'x86_64-35_r09.zip has sha256 {hashlib.sha256(data).hexdigest()}, the recipe pins {pinned}'), got[2])


class TestRecipePinsLinter(unittest.TestCase):
    """linter: reads contrib/platurum/emulator/Dockerfile.emu and images.env as TEXT"""

    OLD_RECIPELESS = 'sha256:e1ea5b82a47fa2a501032f8e3dd5dff05a6622d4ef4a8874239e69126bfb4a1d'   # electrum-android-emu:1

    def steps(self):
        with open(os.path.join(EMU, 'Dockerfile.emu'), encoding='utf-8') as f:
            text = re.sub(r'\\\n\s*', ' ', f.read())
        return [l.strip() for l in text.split('\n') if l.strip() and not l.lstrip().startswith('#')]

    def runs(self):
        return ' '.join(s for s in self.steps() if s.startswith('RUN '))

    def env(self):
        out = {}
        with open(os.path.join(EMU, 'images.env'), encoding='utf-8') as f:
            for line in f:
                if '=' in line and not line.startswith('#'):
                    k, v = line.strip().split('=', 1)
                    out[k] = v
        return out

    def test_every_input_is_pinned(self):
        steps = self.steps()
        stages = {m.group(1) for s in steps for m in [re.match(r'FROM \S+ AS (\w+)$', s)] if m}
        froms = [s.split()[1] for s in steps if s.startswith('FROM ')]
        unpinned_bases = [b for b in froms if b not in stages and not re.fullmatch(r'[\w./:-]+@sha256:[0-9a-f]{64}', b)]
        fetched = re.findall(r'fetch\.sh (\S+) (\S+) (\S+)', self.runs())
        bad_fetch = [f for f in fetched if not (re.fullmatch(r'https://dl\.google\.com/android/repository/\S+\.zip', f[0])
                                                and f[1].isdigit() and re.fullmatch(r'[0-9a-f]{40}', f[2]))]
        unpacked = re.findall(r"unpack\.sh (\S+) (\S+) '?([^' ]+)'? (\S+)", self.runs())
        bad_unpack = [u for u in unpacked if not re.fullmatch(r'[0-9a-f]{64}', u[1]) or set(u[1]) == {'0'}
                      or not re.fullmatch(r'[0-9.]+', u[3])]
        apt = [s for s in steps if 'apt-get install' in s]
        snapshot = re.findall(r'snapshot\.debian\.org/archive/debian/(\d{8}T\d{6}Z)/', ' '.join(steps))
        self.assertEqual({'unpinned bases': [], 'downloads without url/size/sha1': [], 'unpacks without sha256/revision': [],
                          'archives fetched but not unpacked, or unpacked but not fetched': set(),
                          'apt from one dated snapshot': 1},
                         {'unpinned bases': unpinned_bases, 'downloads without url/size/sha1': bad_fetch,
                          'unpacks without sha256/revision': bad_unpack,
                          'archives fetched but not unpacked, or unpacked but not fetched':
                              {os.path.basename(f[0]) for f in fetched} ^ {u[0] for u in unpacked},
                          'apt from one dated snapshot': len(set(snapshot)) if apt else 0})

    def test_the_packages_are_the_briefs(self):
        unpacked = re.findall(r"unpack\.sh \S+ \S+ '?([^' ]+)'? \S+", self.runs())
        self.assertEqual(sorted(['cmdline-tools', 'platform-tools', 'emulator',
                                 'system-images;android-34;google_apis;x86_64',
                                 'system-images;android-35;google_apis;x86_64']), sorted(unpacked))

    def test_only_downloads_use_the_network(self):
        runs = [s for s in self.steps() if s.startswith('RUN ')]
        online = [s[:60] for s in runs if '--network=none' not in s
                  and not re.match(r'RUN (fetch\.sh |apt-get update )', s)
                  and not re.match(r'RUN rm -f /etc/apt/sources\.list\.d/debian\.sources ', s)]
        self.assertEqual([], online)

    def test_images_env_pins_the_recipes_image_and_both_versions(self):
        env = self.env()
        self.assertEqual({'EMU_IMAGE is a full image ID': True, 'EMU_IMAGE is not the recipe-less image': True,
                          'system images': {'34': SYS34, '35': SYS35}, 'default': '34'},
                         {'EMU_IMAGE is a full image ID': bool(re.fullmatch(r'sha256:[0-9a-f]{64}', env['EMU_IMAGE'])),
                          'EMU_IMAGE is not the recipe-less image': env['EMU_IMAGE'] != self.OLD_RECIPELESS,
                          'system images': {k[len('EMU_SYSTEM_IMAGE_'):]: v for k, v in env.items()
                                            if k.startswith('EMU_SYSTEM_IMAGE_')},
                          'default': env['EMU_API_DEFAULT']})


if __name__ == '__main__':
    unittest.main()
