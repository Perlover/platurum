"""Platurum, track cloud-play (BR-260 slice 2b), plan v2 + edits V2-E1, N8 of its checks: linters — every cell here reads product source
as TEXT and is a linter, never behaviour coverage (the behaviour is tests/qml/test_qml_cloud_play.py).

- L1 (acceptance 2, review A/B F1 of cloud-seam): nothing of Google and no import of the Play directory outside electrum/gui/qml/play/ —
  electrum/** (py, qml, java, js, json) and run_electrum; the relative import forms included.
- L1b (N8): no Google Python library inside play/ either (the coordinator's decision: REST over aiohttp).
- V2-E1: the Java glue's public static methods take and return only the types pyjnius needs no class lookup for on a worker.
"""
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PLAY = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'play')
GLUE = os.path.join(PLAY, 'java', 'org', 'electrum', 'cloud', 'DriveAuth.java')

VENDOR = re.compile(r'com\.google|\bgms\b|google\.|googleapiclient|play-services|googleapis|\bgoogle_auth')
PLAY_IMPORT = re.compile(r'from\s+\.+play\b|from\s+electrum\.gui\.qml\.play\b|from\s+electrum\.gui\.qml\s+import\s+play\b'
                         r'|import\s+play\b|[\'"]\.play[\'"]|gui[./]qml[./]play')
ALLOWED_TYPES = {'String[]', 'int', 'boolean', 'void', 'Activity', 'Context', 'Intent', 'String', 'long'}


def _sources():
    for base, dirs, names in os.walk(os.path.join(ROOT, 'electrum')):
        dirs[:] = [d for d in dirs if d != '__pycache__']
        for n in names:
            if n.endswith(('.py', '.qml', '.java', '.js', '.json')):
                yield os.path.join(base, n)
    yield os.path.join(ROOT, 'run_electrum')


class TestNoGoogleOutsideThePlayDirectory(unittest.TestCase):

    def test_l1_common_code_names_nothing_of_google_or_of_the_play_directory(self):
        """linter"""
        files = [p for p in _sources() if not p.startswith(PLAY + os.sep)]
        hits = []
        for p in files:
            with open(p, encoding='utf-8', errors='replace') as f:
                for i, line in enumerate(f, 1):
                    if VENDOR.search(line) or PLAY_IMPORT.search(line):
                        hits.append(f'{os.path.relpath(p, ROOT)}:{i}')
        rel = {os.path.relpath(p, ROOT) for p in files}
        # the hook's file and the router are in the scope
        self.assertEqual({'electrum/gui/qml/__init__.py', 'electrum/gui/qml/qesaf.py', 'run_electrum'},
                         rel & {'electrum/gui/qml/__init__.py', 'electrum/gui/qml/qesaf.py', 'run_electrum'})
        self.assertEqual([], hits)

    def test_l1_the_patterns_catch_the_forms_they_are_for(self):
        """linter (its own reach, on sample lines)"""
        samples = ['from .play import cloud', 'from . import play', 'from .play.cloud import PlayCloud',
                   "importlib.import_module('.play', __package__)", 'from electrum.gui.qml.play import x',
                   'from electrum.gui.qml import play', 'import com.google.android.gms.tasks.Tasks;',
                   'from google.oauth2 import credentials', 'import googleapiclient', "'com.google.android.gms:play-services-auth'",
                   'https://www.googleapis.com/drive/v3', 'import google_auth_oauthlib', 'electrum/gui/qml/play/java/']
        self.assertEqual(samples, [s for s in samples if VENDOR.search(s) or PLAY_IMPORT.search(s)])
        self.assertEqual([], [s for s in ('from .qeplayer import x', 'display = 1', 'Google Authenticator')
                              if VENDOR.search(s) or PLAY_IMPORT.search(s)])

    def test_l1b_no_google_python_library_inside_play(self):
        """linter"""
        lib = re.compile(r'^\s*(import|from)\s+(google|googleapiclient|google_auth\w*|oauth2client)\b')
        hits, n = [], 0
        for base, dirs, names in os.walk(PLAY):
            for name in names:
                if name.endswith('.py'):
                    n += 1
                    with open(os.path.join(base, name), encoding='utf-8') as f:
                        hits += [f'{name}:{i}' for i, line in enumerate(f, 1) if lib.search(line)]
        self.assertEqual((4, []), (n, hits))

    def test_v2_e1_the_glue_s_signatures(self):
        """linter: every public static method of DriveAuth.java, its result and its parameters"""
        with open(GLUE, encoding='utf-8') as f:
            src = f.read()
        methods = re.findall(r'public\s+static\s+(?!final)([\w\[\]]+)\s+(\w+)\s*\(([^)]*)\)', src)
        got = {}
        for ret, name, params in methods:
            types_ = [ret] + [p.strip().rsplit(None, 1)[0] for p in params.split(',') if p.strip()]
            got[name] = sorted(set(types_) - ALLOWED_TYPES)
        # BR-368 (track drive-account, plan v2 D1): + the account chooser and its answer, plain types only
        self.assertEqual({'availability': [], 'silentToken': [], 'startConsent': [], 'tokenFromIntent': [], 'clearToken': [],
                          'chooseAccount': [], 'accountFromIntent': []}, got)
