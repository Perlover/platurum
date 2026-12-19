"""Platurum (BR-640, track android-490, plan v3 D5′ + checks E7, E8, E12): the builder's names and the toolchain guard.

A track that changes the Android toolchain builds under its own image tag and container name (PLATURUM_BUILDER_TAG,
PLATURUM_BUILDER_CONTAINER; default the shared names), and a build script never lets an older ref's own build.sh run
when that ref has another builder image or another Python/OpenSSL: its build.sh would retag the shared image and its
p4a would write another Python or OpenSSL into the shared build cache.

- TestBuilderNames (behaviour): the real contrib/android/build.sh in a temporary tree, a stand-in docker recording each
  call's argv: the image tag and container name it uses, the line it prints, and an invalid name stopping it before docker.
- TestTestScriptGuard, TestReleaseScriptGuard (behaviour): the real build-test-apk.sh and build-release-apk.sh in a
  temporary repository whose committed build.sh is a stand-in writing a canary line; --ref an older commit differing in
  one input each: refused naming the input, the stand-in build.sh never run; an older commit differing only in the
  pyjnius recipe (BR-426's route) builds; the override set while the build tree's build.sh does not read it: refused.
- TestToolchainVerdicts (behaviour, plan v3 D6): the real scripts --verify-only judging an artefact's `### toolchain` lines
  against the tree's python3/openssl recipes: exact versions, `none` and a missing or doubled line refused, Kotlin types
  missing refused.
- TestToolchainSectionLinter (LINTER: the section is cut out of the scripts' TEXT and run with bash on synthetic APKs).
- TestCopyListLinter (LINTER: the guard's function is cut out of the script TEXT and run with bash): the COPY sources it
  reads from the tree's real contrib/android/Dockerfile, from a Dockerfile with the four COPY lines of the base (602bc0ba5),
  and a Dockerfile copying an unlisted file in the continuation form (refused); one version line per recipe.
- TestP4aArgs (behaviour, review PB-1; one LINTER method reading the spec): both scripts refuse a build whose log's p4a
  commands lack the spec's p4a.extra_args (--skip-prebuilt, --no-optimize-python), on p4a command lines recorded from
  real builds (tests/fixtures_android/p4a_run_lines/).

Expected values are literals: the names of plan v3 D5′ (today's shared ones, `electrum-android-builder-img-platurum`,
`electrum-android-builder-cont-platurum`), the five COPY sources of upstream 4.9.0's Dockerfile and the four of the base
(typed from `git show refs/upstream/4.9.0:contrib/android/Dockerfile` and `602bc0ba5:…`, lines 14-15, 191-192/197-198, 225),
the refusal texts of D5′.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BUILD_SH = os.path.join(ROOT, 'contrib', 'android', 'build.sh')
BUILD_TOOLS_UTIL = os.path.join(ROOT, 'contrib', 'build_tools_util.sh')
TEST_SCRIPT = os.path.join(ROOT, 'contrib', 'platurum', 'build-test-apk.sh')
RELEASE_SCRIPT = os.path.join(ROOT, 'contrib', 'platurum', 'build-release-apk.sh')
DOCKERFILE = os.path.join(ROOT, 'contrib', 'android', 'Dockerfile')

SHARED_TAG = 'electrum-android-builder-img-platurum'
SHARED_CONTAINER = 'electrum-android-builder-cont-platurum'
UPSTREAM_COPIES = ['contrib/android/apt.sources.list', 'contrib/android/apt.preferences',
                   'contrib/deterministic-build/requirements-build-base.txt',
                   'contrib/deterministic-build/requirements-build-android.txt',
                   'contrib/android/gradle-verification-metadata.xml']
GUARD_REFUSAL = "the build tree's toolchain differs from this tree's ({}): a ref with another builder image or another " \
                "Python/OpenSSL is not built here (BR-640)"
OVERRIDE_REFUSAL = 'PLATURUM_BUILDER_TAG/PLATURUM_BUILDER_CONTAINER are set, but build.sh in the build tree does not read ' \
                   'them: it would build under the shared names'


def _git(cwd, *args):
    return subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@t', *args], cwd=cwd, check=True,
                          capture_output=True, text=True, timeout=60,
                          env={**os.environ, 'GIT_CONFIG_GLOBAL': '/dev/null', 'GIT_CONFIG_NOSYSTEM': '1'}).stdout


def _write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        f.write(text)


def _recipe(version):
    return f'class R:\n    # PYTHON_VERSION=\n    version = "{version}"\n    sha512sum = "00"\n'


# a toolchain as the guard reads it: the Dockerfile with upstream's five COPY lines (the metadata one in its continuation
# form), each copied file, and the three recipes' versions
TOOLCHAIN = {
    'contrib/android/Dockerfile': ('FROM debian\nCOPY contrib/android/apt.sources.list /etc/apt/sources.list\n'
                                   'COPY contrib/android/apt.preferences /etc/apt/preferences.d/snapshot\n'
                                   'COPY --chown=user contrib/deterministic-build/requirements-build-base.txt /opt/d/\n'
                                   'COPY --chown=user contrib/deterministic-build/requirements-build-android.txt /opt/d/\n'
                                   'COPY --chown=user contrib/android/gradle-verification-metadata.xml \\\n'
                                   '    /opt/p4a/verification-metadata.xml\n'),
    'contrib/android/apt.sources.list': 'deb snapshot a\n',
    'contrib/android/apt.preferences': 'Package: *\n',
    'contrib/android/gradle-verification-metadata.xml': '<verification-metadata/>\n',
    'contrib/deterministic-build/requirements-build-base.txt': 'pip==1\n',
    'contrib/deterministic-build/requirements-build-android.txt': 'build==1\n',
    'contrib/android/p4a_recipes/python3/__init__.py': _recipe('3.14.10'),
    'contrib/android/p4a_recipes/hostpython3/__init__.py': _recipe('3.14.10'),
    'contrib/android/p4a_recipes/openssl/__init__.py': _recipe('3.5.9'),
    'contrib/android/p4a_recipes/pyjnius/__init__.py': 'patches = PyjniusRecipe.patches\n',
}

# one change of an older commit, and what the guard names for it (None: no refusal)
OLDER = {
    'the Dockerfile': ('contrib/android/Dockerfile', TOOLCHAIN['contrib/android/Dockerfile'] + 'RUN true\n',
                       'contrib/android/Dockerfile'),
    # review B I2: every one of the five COPY sources has its row
    'apt.sources.list': ('contrib/android/apt.sources.list', 'deb snapshot b\n', 'contrib/android/apt.sources.list'),
    'apt.preferences': ('contrib/android/apt.preferences', 'Package: other\n', 'contrib/android/apt.preferences'),
    'the Gradle metadata': ('contrib/android/gradle-verification-metadata.xml', '<other/>\n',
                            'contrib/android/gradle-verification-metadata.xml'),
    'requirements-build-base': ('contrib/deterministic-build/requirements-build-base.txt', 'pip==0\n',
                                'contrib/deterministic-build/requirements-build-base.txt'),
    'requirements-build-android': ('contrib/deterministic-build/requirements-build-android.txt', 'build==0\n',
                                   'contrib/deterministic-build/requirements-build-android.txt'),
    'python3 3.11.16': ('contrib/android/p4a_recipes/python3/__init__.py', _recipe('3.11.16'),
                        'contrib/android/p4a_recipes/python3/__init__.py'),
    'hostpython3 3.11.16': ('contrib/android/p4a_recipes/hostpython3/__init__.py', _recipe('3.11.16'),
                            'contrib/android/p4a_recipes/hostpython3/__init__.py'),
    'openssl 3.0.22': ('contrib/android/p4a_recipes/openssl/__init__.py', _recipe('3.0.22'),
                       'contrib/android/p4a_recipes/openssl/__init__.py'),
    'only the pyjnius recipe': ('contrib/android/p4a_recipes/pyjnius/__init__.py',
                                'patches = PyjniusRecipe.patches + ["bound-methods.patch"]\n', None),
}


class TestBuilderNames(unittest.TestCase):
    """behaviour: the real build.sh, a stand-in docker recording the argv of `docker build` and `docker run`"""

    def run_build_sh(self, tmp, name, env_extra):
        tree = os.path.join(tmp, 'tree-' + name)
        os.makedirs(os.path.join(tree, 'contrib', 'android'))
        shutil.copy(BUILD_SH, os.path.join(tree, 'contrib', 'android', 'build.sh'))
        shutil.copy(BUILD_TOOLS_UTIL, os.path.join(tree, 'contrib', 'build_tools_util.sh'))
        bindir = os.path.join(tmp, 'bin-' + name)
        os.makedirs(bindir)
        with open(os.path.join(bindir, 'docker'), 'w', encoding='utf-8') as f:
            f.write('#!/bin/bash\n' f'printf "%s\\0" "$@" > "{tmp}/docker-{name}-$1.argv"\n')
        os.chmod(os.path.join(bindir, 'docker'), 0o755)
        env = {'PATH': bindir + os.pathsep + os.environ['PATH'], 'HOME': tmp, **env_extra}
        r = subprocess.run(['bash', os.path.join(tree, 'contrib', 'android', 'build.sh'), 'qml', 'arm64-v8a', 'debug'],
                           cwd=tree, capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL,
                           start_new_session=True, env=env)
        argv = {}
        for verb in ('build', 'run'):
            p = os.path.join(tmp, f'docker-{name}-{verb}.argv')
            if os.path.exists(p):
                with open(p, encoding='utf-8') as f:
                    argv[verb] = f.read().split('\0')[:-1]
        lines = re.findall(r'builder image: (\S+), container: (\S+)$', re.sub(r'\x1b\[[0-9;]*m', '', r.stdout), re.M)
        return r.returncode, argv, lines

    def names_used(self, argv):
        b, r = argv.get('build', []), argv.get('run', [])
        return (b[b.index('-t') + 1] if '-t' in b else None, r[r.index('--name') + 1] if '--name' in r else None,
                r[r.index('./contrib/android/make_apk.sh') - 1] if './contrib/android/make_apk.sh' in r else None)

    def test_the_names_and_the_line(self):
        rows = {
            'unset': ({}, 0, (SHARED_TAG, SHARED_CONTAINER, SHARED_TAG), [(SHARED_TAG, SHARED_CONTAINER)]),
            'a track\'s own': ({'PLATURUM_BUILDER_TAG': 'electrum-android-builder-img-platurum-br640',
                                'PLATURUM_BUILDER_CONTAINER': 'electrum-android-builder-cont-platurum-br640'}, 0,
                               ('electrum-android-builder-img-platurum-br640', 'electrum-android-builder-cont-platurum-br640',
                                'electrum-android-builder-img-platurum-br640'),
                               [('electrum-android-builder-img-platurum-br640',
                                 'electrum-android-builder-cont-platurum-br640')]),
            'an upper-case tag': ({'PLATURUM_BUILDER_TAG': 'Electrum'}, 1, (None, None, None), []),
            'a tag with a space': ({'PLATURUM_BUILDER_TAG': 'a b'}, 1, (None, None, None), []),
            'a container starting with a dash': ({'PLATURUM_BUILDER_CONTAINER': '-x'}, 1, (None, None, None), []),
        }
        got, want = {}, {}
        with tempfile.TemporaryDirectory() as tmp:
            for i, (name, (env, rc, names, lines)) in enumerate(rows.items()):
                r, argv, printed = self.run_build_sh(tmp, str(i), env)
                got[name] = (r, self.names_used(argv), printed)
                want[name] = (rc, names, lines)
        self.assertEqual(want, got)


class _GuardRepo:
    """a temporary repository: TOOLCHAIN committed as c1 (with an `older` change) and c2 (TOOLCHAIN itself, HEAD); its
    contrib/android/build.sh a stand-in writing `ran` to the canary and failing (or, given, `build_sh_body`)"""

    def __init__(self, tmp, older, *, build_sh_reads_override=True, build_sh_body=None):
        self.tmp = tmp
        self.repo = os.path.join(tmp, 'repo')
        self.canary = os.path.join(tmp, 'canary')
        files = dict(TOOLCHAIN)
        files['contrib/android/make_apk.sh'] = '#!/bin/bash\nexport APP_PACKAGE_DOMAIN=app.platurum.test\n    export APP_PACKAGE_NAME=wallet\n'
        files['contrib/android/build.sh'] = (
            '#!/bin/bash\n# electrum-android-builder-cont-platurum'
            + (' PLATURUM_BUILDER_TAG' if build_sh_reads_override else '') + '\n'
            + (f'echo ran >> "{self.canary}"\nexit 7\n' if build_sh_body is None else build_sh_body))
        files['contrib/platurum/locale/po/ru_RU.po'] = ''
        files['electrum/version.py'] = "ELECTRUM_VERSION = '4.9.0'\nPLATURUM_VERSION = '1.2.3'\n"
        with open(os.path.join(ROOT, 'contrib', 'android', 'get_apk_versioncode.py'), encoding='utf-8') as f:
            files['contrib/android/get_apk_versioncode.py'] = f.read()   # the release script asks it for the code
        older_files = dict(files)
        if older is not None:
            path, text, _ = older
            older_files[path] = text
        for path, text in older_files.items():
            _write(os.path.join(self.repo, path), text)
        os.chmod(os.path.join(self.repo, 'contrib', 'android', 'build.sh'), 0o755)
        _write(os.path.join(self.repo, '.gitignore'), 'dist/\n.buildozer\n.buildozer_*/\n')
        _git(self.repo, 'init', '-q', '-b', 'platurum')
        _git(self.repo, 'add', '-A')
        _git(self.repo, 'commit', '-q', '-m', 'c1')
        self.c1 = _git(self.repo, 'rev-parse', 'HEAD').strip()
        for path, text in files.items():
            _write(os.path.join(self.repo, path), text)
        _git(self.repo, 'add', '-A')
        _git(self.repo, 'commit', '-q', '--allow-empty', '-m', 'c2')
        self.bin = os.path.join(tmp, 'bin')
        os.makedirs(self.bin)
        with open(os.path.join(self.bin, 'docker'), 'w', encoding='utf-8') as f:
            f.write('#!/bin/bash\ncase "$1" in\n    ps) exit 0 ;;\n    image) exit 0 ;;\n    *) exit 2 ;;\nesac\n')
        os.chmod(os.path.join(self.bin, 'docker'), 0o755)

    def ran(self):
        return os.path.exists(self.canary)

    def env(self, **extra):
        return {'PATH': self.bin + os.pathsep + os.environ['PATH'], 'HOME': self.tmp, 'TMPDIR': self.tmp,
                'PLATURUM_LOCK': os.path.join(self.tmp, 'lock'), 'GIT_CONFIG_GLOBAL': '/dev/null',
                'GIT_CONFIG_NOSYSTEM': '1', **extra}


def _guard_outcome(out, rc, ran):
    """(the refusal's named inputs, or 'build.sh ran' when the build tree's build.sh was reached, or the failure line)"""
    m = re.search(r"the build tree's toolchain differs from this tree's \(([^)]*)\)", out)
    if m:
        return ('refused', m.group(1), ran)
    if OVERRIDE_REFUSAL in out:
        return ('refused override', None, ran)
    return ('reached build.sh' if ran else 'other: ' + out[-300:], rc != 0, ran)


class TestTestScriptGuard(unittest.TestCase):
    """behaviour: the real build-test-apk.sh x86_64 --ref c1 in the temporary repository and a temporary build area"""
    maxDiff = None

    def run_case(self, older, *, build_sh_reads_override=True, env=()):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = os.path.realpath(tmp)
            g = _GuardRepo(tmp, older, build_sh_reads_override=build_sh_reads_override)
            _write(os.path.join(g.repo, 'contrib', 'platurum', 'build-test-apk.sh'), open(TEST_SCRIPT).read())
            area = os.path.join(tmp, 'area')
            os.makedirs(area)
            open(os.path.join(area, 'android_debug.keystore'), 'w').close()
            r = subprocess.run(['bash', os.path.join(g.repo, 'contrib', 'platurum', 'build-test-apk.sh'), 'x86_64',
                                '--ref', g.c1], capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL,
                               env=g.env(PLATURUM_BUILD_DIR=area, **dict(env)))
            return _guard_outcome(r.stdout + r.stderr, r.returncode, g.ran())

    def test_an_older_ref_with_another_toolchain_is_never_built(self):
        got = {name: self.run_case(older) for name, older in OLDER.items()}
        want = {name: (('refused', older[2], False) if older[2] else ('reached build.sh', True, True))
                for name, older in OLDER.items()}
        self.assertEqual(want, got)

    def test_the_same_toolchain_reaches_build_sh(self):
        self.assertEqual(('reached build.sh', True, True), self.run_case(None))

    def test_an_override_the_build_tree_does_not_read(self):
        got = {
            'set, read': self.run_case(None, env={'PLATURUM_BUILDER_TAG': 'electrum-android-builder-img-platurum-br640'}),
            'set, not read': self.run_case(None, build_sh_reads_override=False,
                                           env={'PLATURUM_BUILDER_TAG': 'electrum-android-builder-img-platurum-br640'}),
            'unset, not read': self.run_case(None, build_sh_reads_override=False),
        }
        self.assertEqual({'set, read': ('reached build.sh', True, True),
                          'set, not read': ('refused override', None, False),
                          'unset, not read': ('reached build.sh', True, True)}, got)


class TestReleaseScriptGuard(unittest.TestCase):
    """behaviour: the real build-release-apk.sh arm64-v8a --ref c1 in the temporary repository, a new release area"""
    maxDiff = None

    def run_case(self, older):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = os.path.realpath(tmp)
            g = _GuardRepo(tmp, older)
            _write(os.path.join(g.repo, 'contrib', 'platurum', 'build-release-apk.sh'), open(RELEASE_SCRIPT).read())
            r = subprocess.run(['bash', os.path.join(g.repo, 'contrib', 'platurum', 'build-release-apk.sh'), 'arm64-v8a',
                                '--ref', g.c1], capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL,
                               env=g.env(PLATURUM_RELEASE_BUILD_DIR=os.path.join(tmp, 'rel'),
                                         PLATURUM_BUILD_DIR=os.path.join(tmp, 'testarea')))
            return _guard_outcome(r.stdout + r.stderr, r.returncode, g.ran())

    def test_an_older_ref_with_another_toolchain_is_never_built(self):
        rows = {k: OLDER[k] for k in ('the Dockerfile', 'the Gradle metadata', 'openssl 3.0.22', 'only the pyjnius recipe')}
        got = {name: self.run_case(older) for name, older in rows.items()}
        want = {name: (('refused', older[2], False) if older[2] else ('reached build.sh', True, True))
                for name, older in rows.items()}
        self.assertEqual(want, got)


def _toolchain_lines_function():
    with open(TEST_SCRIPT, encoding='utf-8') as f:
        src = f.read()
    start = src.index('\ntoolchain_lines() {\n') + 1
    end = src.index('\nPY\n}\n', start) + len('\nPY\n}\n')
    return src[start:end]


class TestCopyListLinter(unittest.TestCase):
    """LINTER: build-test-apk.sh's toolchain_lines, cut out of the script text, run with bash on trees holding a
    Dockerfile (the same function text stands in build-release-apk.sh: compared below)"""
    maxDiff = None

    def lines_of(self, tree):
        r = subprocess.run(['bash', '-c', _toolchain_lines_function() + '\ntoolchain_lines "$1"', 'x', tree],
                           capture_output=True, text=True, timeout=60)
        return r.returncode, r.stdout, r.stderr

    def copied(self, dockerfile_text):
        with tempfile.TemporaryDirectory() as tmp:
            _write(os.path.join(tmp, 'contrib', 'android', 'Dockerfile'), dockerfile_text)
            rc, out, err = self.lines_of(tmp)
        return rc, sorted(re.findall(r'^contrib/android/Dockerfile copies (\S+)$', out, re.M)), err.strip()

    def test_the_same_function_in_both_scripts(self):
        with open(RELEASE_SCRIPT, encoding='utf-8') as f:
            self.assertIn(_toolchain_lines_function(), f.read())

    def test_the_tree_s_real_dockerfile_copies_exactly_the_five(self):
        with open(DOCKERFILE, encoding='utf-8') as f:
            self.assertEqual((0, sorted(UPSTREAM_COPIES), ''), self.copied(f.read()))

    def test_the_base_dockerfile_s_four(self):
        base = ('FROM debian\nCOPY contrib/android/apt.sources.list /etc/apt/sources.list\n'
                'COPY contrib/android/apt.preferences /etc/apt/preferences.d/snapshot\n'
                'COPY --chown=user contrib/deterministic-build/requirements-build-base.txt /opt/deterministic-build/\n'
                'COPY --chown=user contrib/deterministic-build/requirements-build-android.txt /opt/deterministic-build/\n')
        self.assertEqual((0, sorted(UPSTREAM_COPIES[:4]), ''), self.copied(base))

    def test_an_unlisted_source_in_the_continuation_form_is_refused(self):
        rows = {
            'the unlisted source on the COPY line, its destination on the next':
                'COPY --chown=user contrib/android/extra.txt \\\n    /opt/extra.txt\n',
            # review B I1: a listed source on the COPY line and the unlisted one on a continuation line — seen only when
            # the continuation lines are joined into the instruction
            'a listed source on the COPY line, the unlisted one on a continuation line':
                'COPY --chown=user contrib/android/apt.preferences \\\n    contrib/android/extra.txt \\\n    /opt/extra/\n',
        }
        got = {name: self.copied(TOOLCHAIN['contrib/android/Dockerfile'] + copy)[::2] for name, copy in rows.items()}
        self.assertEqual({name: (1, 'contrib/android/Dockerfile copies contrib/android/extra.txt, which the toolchain '
                                    'check does not compare') for name in rows}, got)

    def test_one_version_line_per_recipe(self):
        with tempfile.TemporaryDirectory() as tmp:
            _write(os.path.join(tmp, 'contrib/android/p4a_recipes/python3/__init__.py'),
                   _recipe('3.14.10') + '    version = "3.14.9"\n')
            rc, _, err = self.lines_of(tmp)
        self.assertEqual((1, 'contrib/android/p4a_recipes/python3/__init__.py: expected exactly one version = "..." line, found 2'),
                         (rc, err.strip()))

    def test_absent_on_one_side_differs_absent_on_both_is_equal(self):
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b, tempfile.TemporaryDirectory() as c:
            _write(os.path.join(a, 'contrib/android/p4a_recipes/openssl/__init__.py'), _recipe('3.5.9'))
            outs = [self.lines_of(t)[1] for t in (a, b, c)]
        self.assertEqual((False, True), (outs[0] == outs[1], outs[1] == outs[2]))



def _toolchain_rows(rec):
    """the toolchain section of recording `rec` changed one way each: (verification text, exit code, a text of the
    output). Expected values: the versions of plan v3 D1 (3.14.10, 3.5.9) and D6's refusal texts"""
    def set_line(key, value):
        lines = rec.split('\n')
        idx = [i for i, l in enumerate(lines) if l.startswith(key + ' ')]
        assert len(idx) == 1, (key, idx)
        if value is None:
            del lines[idx[0]]
        else:
            lines[idx[0]] = f'{key} {value}'
        return '\n'.join(lines)
    return {
        'as recorded': (rec, 0, 'toolchain: cpython 3.14.10, openssl 3.5.9, kotlin_missing 0'),
        'a Python of the same minor (the stale cache)': (set_line('cpython', '3.14.9'), 1,
                                                         "cpython 3.14.9: the @K@'s Python is not the python3 recipe's 3.14.10"),
        'a prefix of the version': (set_line('cpython', '3.14.1'), 1, "cpython 3.14.1: the @K@'s Python is not"),
        'the Python of 1.4.1': (set_line('cpython', '3.11.16'), 1, "cpython 3.11.16: the @K@'s Python is not"),
        'no Python found': (set_line('cpython', 'none'), 1, "cpython none: the @K@'s Python is not"),
        'an OpenSSL of the same minor': (set_line('openssl', '3.5.8'), 1,
                                         "openssl 3.5.8: the @K@'s OpenSSL is not the openssl recipe's 3.5.9"),
        'no OpenSSL found': (set_line('openssl', 'none'), 1, "openssl none: the @K@'s OpenSSL is not"),
        'Kotlin types missing': (set_line('kotlin_missing', '3'), 1,
                                 "kotlin_missing 3: the @K@'s dex files reference Kotlin types no dex defines"),
        'Kotlin not read': (set_line('kotlin_missing', 'none'), 1, 'kotlin_missing none:'),
        'no cpython line': (set_line('cpython', None), 1, "the verification printed no single 'cpython' line"),
        'two openssl lines': (rec.replace('openssl 3.5.9\n', 'openssl 3.5.9\nopenssl 3.5.9\n'), 1,
                              "the verification printed no single 'openssl' line"),
        'no kotlin_missing line': (set_line('kotlin_missing', None), 1,
                                   "the verification printed no single 'kotlin_missing' line"),
    }


class TestToolchainVerdicts(unittest.TestCase):
    """behaviour (plan v3 D6): the real build-test-apk.sh and build-release-apk.sh (APK and --aab) --verify-only on the
    recordings of tests/test_android_variant.py and tests/test_android_release_id.py (their toolchain section set per
    row), in trees carrying the two recipes (3.14.10, 3.5.9)"""
    maxDiff = None

    def test_the_test_script(self):
        from tests.test_android_emulator_build_counters import _StandIn, _test_recording
        from tests.test_android_release_id import toolchain_recipes
        with tempfile.TemporaryDirectory() as tmp:
            tree = os.path.join(tmp, 'tree')
            po = os.path.join(tree, 'contrib', 'platurum', 'locale', 'po')
            os.makedirs(po)
            for i in range(34):  # fork_catalogs 34 in the recording
                open(os.path.join(po, f'l{i:02d}_XX.po'), 'w').close()
            shutil.copy(TEST_SCRIPT, os.path.join(tree, 'contrib', 'platurum', 'build-test-apk.sh'))
            toolchain_recipes(tree)
            _git(tree, 'init', '-q')
            _git(tree, 'add', '-A')
            _git(tree, 'commit', '-q', '-m', 't')
            area = os.path.join(tmp, 'area')
            os.makedirs(area)
            open(os.path.join(area, 'android_debug.keystore'), 'w').close()
            apk = os.path.join(tmp, 'Platurum.apk')
            open(apk, 'w').close()
            docker = _StandIn(tmp)
            got, want = {}, {}
            for name, (out, rc, text) in _toolchain_rows(_test_recording()).items():
                docker.output(out)
                r = subprocess.run(['bash', os.path.join(tree, 'contrib', 'platurum', 'build-test-apk.sh'), '--variant', 'play',
                                    '--ref', 'HEAD', '--verify-only', apk], capture_output=True, text=True, timeout=60,
                                   stdin=subprocess.DEVNULL, env=docker.env(PLATURUM_BUILD_DIR=area))
                got[name] = (r.returncode, text.replace('@K@', 'APK') in r.stdout + r.stderr)
                want[name] = (rc, True)
        self.assertEqual(want, got)

    def test_the_release_script_apk_and_bundle(self):
        from tests.test_android_release_id import RELEASE_VERIFY_OUT, TestReleaseAabVerifyOnly, aab_verify_out
        got, want = {}, {}
        for kind, args, rec in (('APK', (), RELEASE_VERIFY_OUT.format(catalogs=3)), ('AAB', ('--aab',), aab_verify_out())):
            with tempfile.TemporaryDirectory() as tmp:
                for name, (out, rc, text) in _toolchain_rows(rec).items():
                    r = TestReleaseAabVerifyOnly._run(None, os.path.realpath(tmp), out, args)
                    got[f'{kind}: {name}'] = (r.returncode, text.replace('@K@', kind) in r.stdout + r.stderr)
                    want[f'{kind}: {name}'] = (rc, True)
        self.assertEqual(want, got)


def _toolchain_section(script):
    """LINTER helper: the `### toolchain` section of a script's verification container, cut out of the script text"""
    with open(script, encoding='utf-8') as f:
        src = f.read()
    start = src.index('echo "### toolchain (BR-640)"')
    end = src.index('echo "kotlin_missing $k"', start) + len('echo "kotlin_missing $k"')
    return src[start:end]


class TestToolchainSectionLinter(unittest.TestCase):
    """LINTER (it reads the scripts as text): the `### toolchain` section of both verification containers — the same text
    but the file's name — cut out and run with bash on synthetic APKs (made here with zipfile), /tmp replaced by a
    temporary directory and the build tools' dexdump by a stand-in for `dexdump -d` that lists the `DEF:<type>` marks of a
    dex as class descriptors, in dexdump's own form, then the dex's bytes (its references).
    The real dexdump of build-tools 36.0.0 on the v1.4.1 emulator APK's ten dex files (19.12): 901 Kotlin types
    referenced besides kotlin/Metadata, 902 defined, none missing."""
    maxDiff = None

    def test_the_same_section_in_both_scripts(self):
        self.assertEqual(_toolchain_section(TEST_SCRIPT).replace('"/apk/$1"', 'FILE').replace('\n        ', '\n'),
                         _toolchain_section(RELEASE_SCRIPT).replace('"$A"', 'FILE').replace('\n            ', '\n'))

    def run_section(self, members, *, dexdump=True):
        import zipfile
        with tempfile.TemporaryDirectory() as tmp:
            apk = os.path.join(tmp, 'x.apk')
            with zipfile.ZipFile(apk, 'w') as z:
                for name, data in members.items():
                    z.writestr(name, data)
            work = os.path.join(tmp, 'w')
            os.makedirs(os.path.join(work, 'dex'))
            for name, data in members.items():
                if re.fullmatch(r'classes\d*\.dex', name):
                    with open(os.path.join(work, 'dex', name), 'wb') as f:
                        f.write(data)
            bt = os.path.join(tmp, 'bt')
            os.makedirs(bt)
            # unzip as the section calls it (-Z1 <apk>: the names; -p <apk> <name>: the bytes), by zipfile: the image of
            # these cells has no unzip
            with open(os.path.join(bt, 'unzip'), 'w') as f:
                f.write(f'#!{sys.executable}\nimport sys, zipfile\nz = zipfile.ZipFile(sys.argv[2])\n'
                        'if sys.argv[1] == "-Z1":\n    print("\\n".join(z.namelist()))\n'
                        'else:\n    sys.stdout.buffer.write(z.read(sys.argv[3]))\n')
            os.chmod(os.path.join(bt, 'unzip'), 0o755)
            if dexdump:
                with open(os.path.join(bt, 'dexdump'), 'w') as f:
                    # dexdump -d <dex>: a class descriptor line per DEF:<type> mark, then the dex's bytes as text (its
                    # references); a REF:<type> mark is printed only here, as dexdump prints a type an instruction names
                    f.write('#!/bin/bash\n[ "$1" = -d ] || exit 3\ngrep -a -o "DEF:L[^;]*;" "$2" | sed "s/^DEF:/  Class descriptor  : \'/; s/$/\'/"\n'
                            'tr "\\000" "\\n" < "$2"; echo\n')
                os.chmod(os.path.join(bt, 'dexdump'), 0o755)
            section = _toolchain_section(TEST_SCRIPT).replace('"/apk/$1"', '"$APKFILE"').replace('/tmp/', work + '/')
            r = subprocess.run(['bash', '-c', 'set -euo pipefail\n' + section], capture_output=True, text=True, timeout=60,
                               env={**os.environ, 'APKFILE': apk, 'BT': bt, 'PATH': bt + os.pathsep + os.environ['PATH']})
        self.assertEqual(0, r.returncode, r.stderr)
        return {k: v for k, v in (l.split(' ', 1) for l in r.stdout.splitlines() if not l.startswith('#'))
                if k in ('cpython', 'openssl', 'kotlin_missing')}

    def test_the_python_and_the_openssl(self):
        py = b'\x7fELF\x00Python %s\x00' + b'3.14.10\x00(main, Dec 19 2026)\x00'
        rows = {
            'one of each': ({'lib/x86_64/libpython3.14.so': py, 'lib/x86_64/libcrypto.so': b'\x00OpenSSL 3.5.9 1 Sep 2026\x00'},
                            {'cpython': '3.14.10', 'openssl': '3.5.9'}),
            'two versions of the minor in the library': (
                {'lib/x86_64/libpython3.14.so': py + b'3.14.1\x00', 'lib/x86_64/libcrypto.so': b'OpenSSL 3.5.9 x'},
                {'cpython': 'none', 'openssl': '3.5.9'}),
            'the version of another minor only': ({'lib/x86_64/libpython3.14.so': b'\x003.11.16\x00'},
                                                  {'cpython': 'none', 'openssl': 'none'}),
            'two ABIs': ({'lib/x86_64/libpython3.14.so': py, 'lib/arm64-v8a/libpython3.14.so': py,
                          'lib/x86_64/libcrypto.so': b'OpenSSL 3.5.9 x', 'lib/arm64-v8a/libcrypto.so': b'OpenSSL 3.5.9 x'},
                         {'cpython': 'none', 'openssl': 'none'}),
            'no libraries': ({'assets/x': b''}, {'cpython': 'none', 'openssl': 'none'}),
            'two OpenSSL versions': ({'lib/x86_64/libcrypto.so': b'OpenSSL 3.5.9 x\x00OpenSSL 3.0.22 y'},
                                     {'cpython': 'none', 'openssl': 'none'}),
        }
        got = {k: {n: v for n, v in self.run_section(m).items() if n != 'kotlin_missing'} for k, (m, _) in rows.items()}
        self.assertEqual({k: w for k, (_, w) in rows.items()}, got)

    def test_kotlin(self):
        rows = {
            'every referenced type defined': ({'classes.dex': b'Lkotlin/Unit;\x00DEF:Lkotlin/Unit;'}, '0'),
            'a type defined in another dex': ({'classes.dex': b'Lkotlin/jvm/internal/Intrinsics;',
                                               'classes2.dex': b'DEF:Lkotlin/jvm/internal/Intrinsics;'}, '0'),
            'two undefined, one defined': ({'classes.dex': b'Lkotlin/Unit;\x00Lkotlin/Pair;\x00Lkotlin/text/StringsKt;'
                                                           b'\x00DEF:Lkotlin/Unit;'}, '2'),
            'only the annotation kotlin/Metadata': ({'classes.dex': b'Lkotlin/Metadata;\x00Ljava/lang/Object;'}, '0'),
            'no Kotlin at all': ({'classes.dex': b'Ljava/lang/Object;'}, '0'),
        }
        got = {k: self.run_section(m)['kotlin_missing'] for k, (m, _) in rows.items()}
        got['no dexdump'] = self.run_section({'classes.dex': b'Lkotlin/Unit;'}, dexdump=False)['kotlin_missing']
        got['no dex'] = self.run_section({'assets/x': b''})['kotlin_missing']
        self.assertEqual({**{k: w for k, (_, w) in rows.items()}, 'no dexdump': 'none', 'no dex': 'none'}, got)


P4A_RUN_LINES = os.path.join(ROOT, 'tests', 'fixtures_android', 'p4a_run_lines')
SPEC = os.path.join(ROOT, 'contrib', 'android', 'buildozer_qml.spec')
P4A_STEP = 'check the p4a arguments in the build log (BR-640)'
# the end of every recorded line: the spec's p4a.extra_args, which buildozer appends to a p4a command last
RECORDED_EXTRA = ", '--no-optimize-python', '--skip-prebuilt']"


def _recorded_p4a_lines(name):
    """the three p4a command lines recorded from a real build's log (tests/fixtures_android/README.md): the `aab -h`
    probe, create, apk"""
    with open(os.path.join(P4A_RUN_LINES, name), encoding='utf-8') as f:
        return f.read().splitlines()


def _p4a_outcome(out, rc):
    """(the step the run failed at, and the refusal's text when it is the p4a check's), or ('OK', the exit code)"""
    m = re.search(r"FAILED at step '([^']*)': (.*)", out)
    if m is None:
        return ('OK', rc)
    return (m.group(1), m.group(2) if m.group(1) == P4A_STEP else None)


class TestP4aArgs(unittest.TestCase):
    """behaviour (review of track android-490, PB-1): the spec's p4a.extra_args (--skip-prebuilt: without it p4a installs
    a wheel pip finds for a requirement instead of building the pinned recipe, no hash checked; --no-optimize-python)
    are refused by both build scripts when a p4a command of the build's log lacks them. The real build-test-apk.sh
    (the guard's temporary repository, a stand-in build.sh printing the log and ending 0: a pass reaches `locate APK`,
    where it fails with no APK) and the real build-release-apk.sh (tests/test_android_release_id.py's _ClonePrep: a pass
    ends OK), each on the p4a command lines recorded from a real build of its own (tests/fixtures_android/p4a_run_lines/),
    changed one way per row. Expected values: the check's step and refusal texts, typed."""
    maxDiff = None
    PASSES = {'test': ('locate APK', None), 'release': ('OK', 0)}

    def run_test_script(self, log_text):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = os.path.realpath(tmp)
            g = _GuardRepo(tmp, None, build_sh_body='cat "$STANDIN_P4A_LOG"\nexit 0\n')
            _write(os.path.join(g.repo, 'contrib', 'platurum', 'build-test-apk.sh'), open(TEST_SCRIPT).read())
            area = os.path.join(tmp, 'area')
            os.makedirs(area)
            open(os.path.join(area, 'android_debug.keystore'), 'w').close()
            log = os.path.join(tmp, 'p4a.log')
            _write(log, log_text)
            r = subprocess.run(['bash', os.path.join(g.repo, 'contrib', 'platurum', 'build-test-apk.sh'), 'x86_64',
                                '--ref', g.c1], capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL,
                               env=g.env(PLATURUM_BUILD_DIR=area, STANDIN_P4A_LOG=log))
            return _p4a_outcome(r.stdout + r.stderr, r.returncode)

    def run_release_script(self, log_text):
        from tests.test_android_release_id import _ClonePrep
        with tempfile.TemporaryDirectory() as tmp:
            c = _ClonePrep(os.path.realpath(tmp))
            log = os.path.join(c.t, 'p4a.log')
            _write(log, log_text)
            r = c.run(env={'STANDIN_P4A_LOG': log})
            return _p4a_outcome(r.stdout + r.stderr, r.returncode)

    def test_the_recorded_lines_changed_one_way_each(self):
        def without(line, flag):
            self.assertEqual(1, line.count(f", '{flag}'"), line[:120])
            return line.replace(f", '{flag}'", '')
        lack = '{} of the p4a command lines in the build log lack {} (contrib/android/buildozer_qml.spec p4a.extra_args)'
        got, want = {}, {}
        for script, name, run in (('test', 'test-arm64-v8a.log', self.run_test_script),
                                  ('release', 'release-arm64-v8a.log', self.run_release_script)):
            lines = _recorded_p4a_lines(name)
            self.assertEqual(["aab', '-h", 'create', 'apk'],
                             [re.search(r"'pythonforandroid\.toolchain', '(aab', '-h|[a-z]+)'", l).group(1) for l in lines])
            probe, create, package = lines
            rows = {
                'as recorded': ([probe, create, package], None),
                'without --skip-prebuilt (the spec without it)': ([without(l, '--skip-prebuilt') for l in lines],
                                                                  lack.format(2, '--skip-prebuilt')),
                'without --no-optimize-python': ([without(l, '--no-optimize-python') for l in lines],
                                                 lack.format(2, '--no-optimize-python')),
                '--skip-prebuilt on the create line only': ([probe, create, without(package, '--skip-prebuilt')],
                                                            lack.format(1, '--skip-prebuilt')),
                'no create line': ([probe, package], 'the build log holds no p4a create command line'),
                'only the probe of the package command': ([probe, create],
                                                          'the build log holds no p4a apk or aab command line'),
            }
            for row, (log_lines, refusal) in rows.items():
                got[(script, row)] = run('\n'.join(log_lines) + '\n')
                want[(script, row)] = self.PASSES[script] if refusal is None else (P4A_STEP, refusal)
        self.assertEqual(want, got)

    def test_the_tree_s_spec_reaches_the_log_with_both(self):
        """LINTER (it reads contrib/android/buildozer_qml.spec): the recorded lines with their spec part replaced by the
        tree's p4a.extra_args as buildozer passes them — split by shlex and appended to every p4a command last
        (buildozer/targets/android.py:117-118 and 132 in the builder image electrum-android-builder-img-platurum-br640,
        buildozer 6c4a4de), the list printed with repr — pass both scripts: the spec without a flag makes every build
        refuse its own log"""
        import configparser
        import shlex
        spec = configparser.ConfigParser(allow_no_value=True, interpolation=None)
        spec.read(SPEC, encoding='utf-8')
        words = shlex.split(spec.get('app', 'p4a.extra_args', fallback=''))

        def from_spec(name):
            lines = _recorded_p4a_lines(name)
            self.assertEqual([True] * 3, [l.endswith(RECORDED_EXTRA) for l in lines])
            return ''.join(l[:-len(RECORDED_EXTRA)] + ''.join(', ' + repr(w) for w in words) + ']\n' for l in lines)
        got = {'test': self.run_test_script(from_spec('test-arm64-v8a.log')),
               'release': self.run_release_script(from_spec('release-arm64-v8a.log'))}
        self.assertEqual(self.PASSES, got)


if __name__ == '__main__':
    unittest.main()
