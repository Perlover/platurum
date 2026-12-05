"""Platurum (BR-426, track crash-v56-426, plan v3 §3, §5): pyjnius' bound methods in the APK.

pyjnius 1.7.0 wrote the receiver of an instance call onto the method descriptor every proxy of the class shares, in every
thread; two threads calling one method on two objects then ran with each other's receiver, possibly a deleted reference
(the native crash of v56 during a payment: the channel backup writes its places on parallel threads). The cure is a
patch in our p4a recipe (contrib/android/p4a_recipes/pyjnius/patches/bound-methods.patch) that returns bound copies and
marks the built jnius.so with PLATURUM_BOUND_METHODS. A build cache that already holds a pyjnius build never reads the
recipe, so the build scripts check the marker in the APK/bundle against the recipe of the tree they build.

- TestRecipeAndPatchLinter (LINTER: reads the recipe and the patch as text, executes neither): the patch is appended to
  the upstream list by an absolute path built from __file__; the three writers of the shared receiver are removed and no
  added line writes one; the guard of the method-ID lookup and the static return; the marker.
- TestTheTwoWayCheck (behaviour): the real contrib/platurum/build-test-apk.sh and build-release-apk.sh (APK and --aab)
  --verify-only in a temporary repository, a stand-in docker printing a recorded verification (the recordings of
  tests/test_android_variant.py and tests/test_android_release_id.py) with the bound_methods line set per case; the tree's
  recipe lists the patch or not. Expected outcomes are the rules of plan v3 §3 (marker present exactly when the recipe
  lists the patch; a missing line and `none` refused in both trees), written here as literals.
"""
import ast
import os
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RECIPE = os.path.join(ROOT, 'contrib', 'android', 'p4a_recipes', 'pyjnius', '__init__.py')
PATCH = os.path.join(ROOT, 'contrib', 'android', 'p4a_recipes', 'pyjnius', 'patches', 'bound-methods.patch')
TEST_SCRIPT = os.path.join(ROOT, 'contrib', 'platurum', 'build-test-apk.sh')

# a recipe as the tree carries it: only the line the scripts look for matters to them
RECIPE_WITH = 'patches = PyjniusRecipe.patches + [os.path.join(os.path.dirname(__file__), "patches", "bound-methods.patch")]\n'
RECIPE_WITHOUT = 'patches = PyjniusRecipe.patches\n'


def patch_files():
    """{file: (removed lines, added lines)} of the unified diff"""
    files, cur = {}, None
    with open(PATCH, encoding='utf-8') as f:
        for line in f.read().splitlines():
            if line.startswith('+++ b/'):
                cur = line[len('+++ b/'):]
                files[cur] = ([], [])
            elif line.startswith('--- '):
                continue
            elif cur and line.startswith('-'):
                files[cur][0].append(line[1:])
            elif cur and line.startswith('+'):
                files[cur][1].append(line[1:])
    return files


class TestRecipeAndPatchLinter(unittest.TestCase):
    """linter: the recipe and the patch read as text (plan v3 §5 K1; plan check v2 E1, N11; plan check v3 Na)"""

    def test_the_recipe_appends_the_patch_by_an_absolute_path(self):
        with open(RECIPE, encoding='utf-8') as f:
            tree = ast.parse(f.read())
        cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'PyjniusRecipePinned')
        value = next(n.value for n in cls.body if isinstance(n, ast.Assign) and n.targets[0].id == 'patches')
        self.assertEqual('PyjniusRecipe.patches + [os.path.join(os.path.dirname(__file__), \'patches\', \'bound-methods.patch\')]',
                         ast.unparse(value))
        self.assertTrue(os.path.isfile(PATCH))

    def test_the_writers_of_the_shared_receiver_are_removed(self):
        files = patch_files()
        self.assertEqual(['jnius/jnius_export_class.pxi', 'jnius/jnius.pyx'], list(files))
        removed, added = files['jnius/jnius_export_class.pxi']
        writers = [line.strip() for line in removed if re.match(r'\s*(self|jm)\.j_self\s*=', line)]
        # the two __get__ writers, the __call__ writer, and the two resets of the shared descriptor on a class access
        self.assertEqual(['self.j_self = None', 'self.j_self = jc.j_self', 'self.j_self = None', 'self.j_self = jc.j_self',
                          'jm.j_self = self.j_self'], writers)
        self.assertEqual([], [line for line in added if re.match(r'\s*(self|jm)\.j_self\s*=', line)])
        # the copy carries the receiver; the method ID is looked up on the shared descriptor only with a known class (Na);
        # a static method is returned as it is (N3)
        self.assertIn('        bm.j_self = j_self', added)
        guard = added.index('        if self.j_cls != NULL:')
        self.assertEqual('            self.ensure_method()', added[guard + 1])
        self.assertIn('        if obj is None or self.is_static:', added)
        self.assertIn('        return jm._bound(self.j_self).__call__(*args, **kwargs)', added)

    def test_the_marker(self):
        _removed, added = patch_files()['jnius/jnius.pyx']
        self.assertIn('PLATURUM_BOUND_METHODS = 1', added)


class TestTheTwoWayCheck(unittest.TestCase):
    """behaviour: the real scripts' --verify-only, a stand-in docker (plan v3 §3, §5 K2; plan check v3 Nd)"""
    maxDiff = None

    def set_recipe(self, tree, with_patch):
        d = os.path.join(tree, 'contrib', 'android', 'p4a_recipes', 'pyjnius')
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, '__init__.py'), 'w', encoding='utf-8') as f:
            f.write(RECIPE_WITH if with_patch else RECIPE_WITHOUT)

    def run_test_script(self, tmp, output, with_patch):
        tree = os.path.join(tmp, 'tree')
        if not os.path.exists(tree):
            po = os.path.join(tree, 'contrib', 'platurum', 'locale', 'po')
            os.makedirs(po)
            for i in range(34):  # fork_catalogs 34 in the recorded outputs
                open(os.path.join(po, f'l{i:02d}_XX.po'), 'w').close()
            shutil.copy(TEST_SCRIPT, os.path.join(tree, 'contrib', 'platurum', 'build-test-apk.sh'))
            for cmd in (['git', 'init', '-q'], ['git', 'add', '-A'],
                        ['git', '-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-q', '-m', 't']):
                subprocess.run(cmd, cwd=tree, check=True, capture_output=True, timeout=60)
            area = os.path.join(tmp, 'area')
            os.makedirs(area)
            open(os.path.join(area, 'android_debug.keystore'), 'w').close()
            os.makedirs(os.path.join(tmp, 'apk'))
            open(os.path.join(tmp, 'apk', 'Platurum.apk'), 'w').close()
            bindir = os.path.join(tmp, 'bin')
            os.makedirs(bindir)
            with open(os.path.join(bindir, 'docker'), 'w', encoding='utf-8') as f:
                f.write('#!/bin/bash\ncase "$1" in\n    image) exit 0 ;;\n'
                        f'    run) cat "{tmp}/verify.out" ;;\n    *) exit 2 ;;\nesac\n')
            os.chmod(os.path.join(bindir, 'docker'), 0o755)
        self.set_recipe(tree, with_patch)
        with open(os.path.join(tmp, 'verify.out'), 'w', encoding='utf-8') as f:
            f.write(output)
        r = subprocess.run(['bash', os.path.join(tree, 'contrib', 'platurum', 'build-test-apk.sh'), '--variant', 'play',
                            '--ref', 'HEAD', '--verify-only', os.path.join(tmp, 'apk', 'Platurum.apk')],
                           capture_output=True, text=True, timeout=60,
                           env={'PATH': os.path.join(tmp, 'bin') + os.pathsep + os.environ['PATH'], 'HOME': tmp,
                                'PLATURUM_BUILD_DIR': os.path.join(tmp, 'area')})
        return r.returncode, r.stdout + r.stderr

    # the outcome of every case: (exit code, the text the output must contain); literals of plan v3 §3
    OK_TEST = (0, 'verify OK (play)')
    OK_RELEASE = (0, 'build-release-apk: verify OK: app.platurum.wallet 1.2.3')
    STALE = (1, 'bound_methods 0: the recipe lists bound-methods.patch')
    FOREIGN = (1, 'bound_methods 1: the ')
    NO_LINE = (1, "the verification printed no 'bound_methods' line")
    NONE = (1, "bound_methods is 'none'")

    def cases(self, ok):
        return {
            ('patched', '1'): ok, ('patched', '0'): self.STALE, ('patched', None): self.NO_LINE, ('patched', 'none'): self.NONE,
            ('plain', '0'): ok, ('plain', '1'): self.FOREIGN, ('plain', None): self.NO_LINE, ('plain', 'none'): self.NONE,
        }

    @staticmethod
    def with_bound(output, value, *, before=None):
        """the recorded output with its bound_methods line set to `value` (None: no line)"""
        lines = [l for l in output.split('\n') if not l.startswith('bound_methods ')]
        if value is not None:
            at = lines.index(before) if before else len(lines) - 1
            lines.insert(at, 'bound_methods ' + value)
        return '\n'.join(lines)

    def test_the_test_script(self):
        from tests.test_android_variant import RECORDED_PLAY
        play = RECORDED_PLAY.replace("application-label:'Platurum'\n", "application-label:'Test Platurum'\n") \
                            .replace("application: label='Platurum' ", "application: label='Test Platurum' ")
        got, want = {}, {}
        with tempfile.TemporaryDirectory() as tmp:
            for (tree, value), (rc, text) in self.cases(self.OK_TEST).items():
                r_rc, out = self.run_test_script(tmp, self.with_bound(play, value, before='### apksigner'), tree == 'patched')
                got[(tree, value)] = (r_rc, text in out)
                want[(tree, value)] = (rc, True)
        self.assertEqual(want, got)

    def test_the_release_script_apk_and_bundle(self):
        from tests.test_android_release_id import RELEASE_VERIFY_OUT, TestReleaseAabVerifyOnly, aab_verify_out
        got, want = {}, {}
        for kind, output in (((), RELEASE_VERIFY_OUT.format(catalogs=3)), (('--aab',), aab_verify_out())):
            with tempfile.TemporaryDirectory() as tmp:
                tmp = os.path.realpath(tmp)
                TestReleaseAabVerifyOnly._run(self, tmp, '', kind=kind)  # makes the tree (an empty output: refused)
                for (tree, value), (rc, text) in self.cases(self.OK_RELEASE).items():
                    self.set_recipe(os.path.join(tmp, 'tree'), tree == 'patched')
                    r = TestReleaseAabVerifyOnly._run(self, tmp, self.with_bound(output, value), kind=kind)
                    key = (kind[0] if kind else 'apk', tree, value)
                    got[key] = (r.returncode, text in r.stdout + r.stderr)
                    want[key] = (rc, True)
        self.assertEqual(want, got)


if __name__ == '__main__':
    unittest.main()
