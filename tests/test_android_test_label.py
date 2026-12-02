"""Platurum, track invoice-test-label (BR-226): the launcher label per build — «Test Platurum» for a test build
(app.platurum.test.electrum), «Platurum» for the release (app.platurum.wallet), whatever the environment brings.

Linter (it reads make_apk.sh as text): TestLabelPerBuildLinter cuts out of make_apk.sh the part from the test package id
through the per-ABI dispatch (the same segment tests/test_android_release_id.py runs) and runs it per build mode with a
stand-in for make on PATH that plays buildozer's reading of the title: the environment variable APP_TITLE overrides the
spec's `title` (buildozer's set_config_token_from_env: SECTION_TOKEN), and the title is the label (p4a --name, the
app_name of the launcher). The release command reaches the same segment as `make_apk.sh qml <arch> release-unsigned`
(build-release-apk.sh → build.sh; its argv is pinned by tests/test_android_release_id.py) and the bundle as
`release-unsigned-aab`.
Expected values: the labels decided by the coordinator for BR-226, typed by hand.
"""
import configparser
import os
import shutil
import subprocess
import tempfile
import unittest

from tests.test_android_release_id import MAKE_APK, SPEC, version_tree


class TestLabelPerBuildLinter(unittest.TestCase):
    """linter: reads make_apk.sh as text; its mode segment runs in bash with a stand-in for make"""

    def setUp(self):
        with open(MAKE_APK, encoding='utf-8') as f:
            self.src = f.read()

    def _label(self, tmp, *args, env=None):
        config = configparser.ConfigParser(allow_no_value=True)
        config.read(SPEC, encoding='utf-8')
        spec_title = config.get('app', 'title')
        project = os.path.join(tmp, 'project')
        contrib_android = version_tree(project)
        os.makedirs(os.path.join(project, 'dist'))
        open(os.path.join(contrib_android, 'android_debug.keystore'), 'w').close()  # no keytool
        bindir = os.path.join(tmp, 'bin')
        os.makedirs(bindir)
        with open(os.path.join(bindir, 'make'), 'w', encoding='utf-8') as f:
            f.write(f'''#!/bin/bash
title="${{APP_TITLE-{spec_title}}}"
echo "$1 $APP_ANDROID_ARCHS label=$title" >> "{tmp}/make.log"
name="${{APP_PACKAGE_NAME:-Electrum}}"
if [ "${{APP_ANDROID_RELEASE_ARTIFACT:-}}" = aab ]; then echo fresh > "{project}/dist/$name-1.2.3-$APP_ANDROID_ARCHS-release.aab"
elif [ "$1" = apk ]; then echo fresh > "{project}/dist/$name-1.2.3-$APP_ANDROID_ARCHS-debug.apk"
elif [ -n "${{P4A_RELEASE_KEYALIAS+x}}" ]; then echo fresh > "{project}/dist/$name-1.2.3-$APP_ANDROID_ARCHS-release.apk"
else echo fresh > "{project}/dist/$name-1.2.3-$APP_ANDROID_ARCHS-release-unsigned.apk"
fi
''')
        os.chmod(os.path.join(bindir, 'make'), 0o755)
        start = self.src.index('\nexport APP_PACKAGE_DOMAIN=app.platurum.test\n') + 1
        segment = self.src[start:self.src.index('\npopd\n', start) + 1]
        shutil.copy(SPEC, os.path.join(contrib_android, 'buildozer_qml.spec'))  # store_permissions reads it
        harness = f'''set -e
fail() {{ echo "FAIL: $*" >&2; exit 1; }}
info() {{ echo "INFO: $*"; }}
PROJECT_ROOT="{project}"
CONTRIB_ANDROID="{contrib_android}"
ELEC_APK_GUI=qml
cd "$CONTRIB_ANDROID"
{segment}'''
        run_env = {'PATH': bindir + os.pathsep + os.environ['PATH'], 'HOME': tmp}
        run_env.update(env or {})
        r = subprocess.run(['bash', '-c', harness, 'make_apk.sh', 'qml', *args], capture_output=True, text=True,
                           timeout=60, env=run_env)
        log = ''
        if os.path.exists(os.path.join(tmp, 'make.log')):
            with open(os.path.join(tmp, 'make.log')) as f:
                log = f.read()
        return r, log

    def test_the_label_per_build(self):
        for args, env, want in (
                (('arm64-v8a', 'debug'), None, 'apk arm64-v8a label=Test Platurum\n'),
                (('x86_64', 'debug'), None, 'apk x86_64 label=Test Platurum\n'),
                (('arm64-v8a', 'release-unsigned'), None, 'release arm64-v8a label=Platurum\n'),
                (('arm64-v8a', 'release', 'pw'), None, 'release arm64-v8a label=Platurum\n'),
                (('arm64-v8a', 'release-unsigned-aab'), None, 'release arm64-v8a label=Platurum\n'),
                # a title the environment brings never reaches the release, nor a test build
                (('arm64-v8a', 'release-unsigned'), {'APP_TITLE': 'Test Platurum'}, 'release arm64-v8a label=Platurum\n'),
                (('arm64-v8a', 'debug'), {'APP_TITLE': 'Platurum'}, 'apk arm64-v8a label=Test Platurum\n')):
            with self.subTest(args=args, env=env), tempfile.TemporaryDirectory() as tmp:
                r, log = self._label(tmp, *args, env=env)
                self.assertEqual((0, want), (r.returncode, log), r.stderr)


if __name__ == '__main__':
    unittest.main()
