"""Platurum (BR-426, track crash-v56-426, plan v3 §3, §5): pyjnius' bound methods in the APK.

pyjnius 1.7.0 wrote the receiver of an instance call onto the method descriptor every proxy of the class shares, in every
thread; two threads calling one method on two objects then ran with each other's receiver, possibly a deleted reference
(the native crash of v56 during a payment: the channel backup writes its places on parallel threads). The cure is a
patch in our p4a recipe (contrib/android/p4a_recipes/pyjnius/patches/bound-methods.patch) that returns bound copies and
marks the built jnius.so with PLATURUM_BOUND_METHODS. A build cache that already holds a pyjnius build never reads the
recipe, so the build scripts check the marker in the APK/bundle against the recipe of the tree they build.

- TestRecipeAndPatchLinter (LINTER: reads the recipe and the patch as text, executes neither): the patch is appended to
  the upstream list by an absolute path built from __file__; the three writers of the shared receiver are removed and no
  added line writes one; both bound copies are NEW objects (`__new__`) given every field of their class, then returned
  (fix round 1, review A F2: an alias `bm = self` writes the shared receiver again); the guard of the method-ID lookup
  and the static return; the marker.
- TestTheTwoWayCheck (behaviour): the real contrib/platurum/build-test-apk.sh and build-release-apk.sh (APK and --aab)
  --verify-only in a temporary repository, a stand-in docker printing a recorded verification (the recordings of
  tests/test_android_variant.py and tests/test_android_release_id.py) with the bound_methods line set per case; the tree's
  recipe lists the patch or not. Expected outcomes are the rules of plan v3 §3 (marker present exactly when the recipe
  lists the patch; a missing line and `none` refused in both trees), written here as literals. A present marker is
  MARKER_LINES, the count of real cured artefacts (fix round 1, review B F2). Fix round 1 (review B F1): the release
  script's BUILD path too (tests/test_android_release_id.py's _ClonePrep), where it reads the expectation from the clone
  after the checkout and the --with-diff are applied.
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

# the bound_methods count of a cured artefact (fix round 1, review B F2): 2 — measured 05.12.2026 on both cured test APKs
# of this track, .apk-build/area-crash-v56-426/out/Platurum-test-2026-12-05-043850-x86_64-e1b188137-wd.apk (sha256
# 1057f5aa…) and …-045258-arm64-v8a-e1b188137-wd.apk (sha256 8f1c5044…): the scripts' extraction (unzip -p
# lib/<abi>/libpybundle.so | tar -xzOf - …/jnius/jnius.so | grep -a -c PLATURUM_BOUND_METHODS) prints 2 on each, as
# their build records (the .txt next to each) do
MARKER_LINES = '2'

# the fields of pyjnius 1.7.0's two method classes (fix round 1, review A F2), from their cdef declarations in
# jnius/jnius_export_class.pxi of the pinned 1.7.0.zip (sha512 a192c30e…, the recipe's): JavaMethod :780-789,
# JavaMultipleMethod :1085-1090. A copy leaving one out calls with its __cinit__ default (NULL/None) instead
JAVA_METHOD_FIELDS = ('j_method', 'j_cls', 'j_self', 'name', 'classname', 'definition', 'is_static', 'is_varargs',
                      'definition_return', 'definition_args')
JAVA_MULTIPLE_METHOD_FIELDS = ('j_self', 'definitions', 'static_methods', 'instance_methods', 'name', 'classname')
COPY_FIELD = re.compile(r'\s*bm\.(\w+) = (.*)$')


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


def bound_copies(added):
    """every run of consecutive `bm.<field> = <source>` lines among `added`: (the line before the run, the run's
    (field, source) pairs sorted, the line after the run)"""
    runs, i = [], 0
    while i < len(added):
        if not COPY_FIELD.match(added[i]):
            i += 1
            continue
        j = i
        while j < len(added) and COPY_FIELD.match(added[j]):
            j += 1
        runs.append((added[i - 1] if i else None, sorted(COPY_FIELD.match(l).groups() for l in added[i:j]),
                     added[j] if j < len(added) else None))
        i = j
    return runs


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

    def test_the_bound_copies_are_new_objects_with_every_field(self):
        """fix round 1 (review A F2): each copy is made by __new__, never an alias of the shared descriptor (`bm = self`
        would write the shared receiver through `bm.j_self`: the defect itself), is given every field of its class —
        each from the descriptor, the receiver from the caller — and is what the method returns"""
        _removed, added = patch_files()['jnius/jnius_export_class.pxi']
        receiver = {'j_self': 'j_self'}                 # JavaMethod._bound(self, LocalRef j_self)
        receiver_multiple = {'j_self': 'jc.j_self'}     # JavaMultipleMethod.__get__: cdef JavaClass jc = obj
        self.assertEqual([
            ('        bm = JavaMethod.__new__(JavaMethod, self.definition)',
             sorted((f, receiver.get(f, 'self.' + f)) for f in JAVA_METHOD_FIELDS),
             '        return bm'),
            ('        cdef JavaMultipleMethod bm = JavaMultipleMethod.__new__(JavaMultipleMethod, self.definitions)',
             sorted((f, receiver_multiple.get(f, 'self.' + f)) for f in JAVA_MULTIPLE_METHOD_FIELDS),
             '        return bm'),
        ], bound_copies(added))

    def test_the_marker(self):
        _removed, added = patch_files()['jnius/jnius.pyx']
        self.assertIn('PLATURUM_BOUND_METHODS = 1', added)


class TestTheTwoWayCheck(unittest.TestCase):
    """behaviour: the real scripts' --verify-only, a stand-in docker (plan v3 §3, §5 K2; plan check v3 Nd); the release
    script's build path (fix round 1, review B F1)"""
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
            from tests.test_android_release_id import toolchain_recipes
            toolchain_recipes(tree)   # BR-640: the recipes the script reads its expected toolchain from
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
    OK_RELEASE_BUILD = (0, 'build-release-apk: OK')
    STALE = (1, 'bound_methods 0: the recipe lists bound-methods.patch')
    FOREIGN = (1, f'bound_methods {MARKER_LINES}: the ')
    NO_LINE = (1, "the verification printed no 'bound_methods' line")
    NONE = (1, "bound_methods is 'none'")

    def cases(self, ok):
        return {
            ('patched', MARKER_LINES): ok, ('patched', '0'): self.STALE, ('patched', None): self.NO_LINE,
            ('patched', 'none'): self.NONE,
            ('plain', '0'): ok, ('plain', MARKER_LINES): self.FOREIGN, ('plain', None): self.NO_LINE, ('plain', 'none'): self.NONE,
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

    def release_route(self, c, route):
        """commits the route's recipe into _ClonePrep's repository; returns the run's arguments"""
        def commit(with_patch, message):
            self.set_recipe(c.repo, with_patch)
            c.git('add', '-A', cwd=c.repo)
            c.git('commit', '-q', '-m', message, cwd=c.repo)
            return c.git('rev-parse', 'HEAD', cwd=c.repo).strip()
        if route == 'committed':
            commit(True, 'cured')
            return ()
        if route == 'with-diff':
            commit(False, 'plain')
            self.set_recipe(c.repo, True)   # the cure as the tree's uncommitted diff
            return ('--with-diff', c.repo)
        older = commit(False, 'plain')      # 'older-ref': an older commit, built from a tree whose HEAD lists the patch
        commit(True, 'cured')
        return ('--ref', older)

    def test_the_release_build_path(self):
        """fix round 1 (review B F1, its scratch cell TestReleaseBuildPathBoundMethods widened): the real
        build-release-apk.sh BUILD path (tests/test_android_release_id.py's _ClonePrep: a stand-in build.sh, a stand-in
        docker printing H1's recorded verification with the bound_methods line set per case) decides «want 1 / want 0»
        from the recipe of the CLONE, after the checkout of the ref and after --with-diff is applied — not from the tree
        the script runs in, not before the clone is made or the diff applied. Three routes: the recipe listing the patch
        committed at the built ref (plan v3 D3: 1.0.3 as a branch from f48d72d9f + the cure); the built ref's recipe plain
        and the cure arriving by --with-diff (that build before the branch is committed: --ref f48d72d9f --with-diff);
        an older ref with the plain recipe built from a tree whose HEAD lists the patch. Outcomes: the rules of plan v3
        §3 as in the --verify-only cases, the build's own success line for a pass."""
        from tests.test_android_release_id import RELEASE_VERIFY_OUT, _ClonePrep
        cases = {
            ('committed', '0'): self.STALE, ('committed', MARKER_LINES): self.OK_RELEASE_BUILD,
            ('with-diff', '0'): self.STALE, ('with-diff', MARKER_LINES): self.OK_RELEASE_BUILD,
            ('older-ref', '0'): self.OK_RELEASE_BUILD, ('older-ref', MARKER_LINES): self.FOREIGN,
        }
        got, want = {}, {}
        for (route, value), (rc, text) in cases.items():
            with tempfile.TemporaryDirectory() as tmp:
                c = _ClonePrep(os.path.realpath(tmp))
                args = self.release_route(c, route)
                with open(os.path.join(c.t, 'verify.out'), 'w', encoding='utf-8') as f:
                    f.write(self.with_bound(RELEASE_VERIFY_OUT.format(catalogs=1), value))
                r = c.run(*args)
                got[(route, value)] = (r.returncode, text in r.stdout + r.stderr)
                want[(route, value)] = (rc, True)
        self.assertEqual(want, got)


if __name__ == '__main__':
    unittest.main()
