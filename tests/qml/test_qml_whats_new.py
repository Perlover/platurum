"""Platurum, track whats-new (BR-256): the red dots of "What's new" — the mechanism (electrum/gui/qml/qenews.py), the order
of the start, the release notes check (contrib/platurum/release-notes/check.py) and the release build's count.

Expected values are literals of design whats-new v2 (sections 4.4-4.6, 6.3, 8.2, 8.6) and of the brief: the app's
version is 1.0.1, the floor (the last version without the mechanism) 1.0.0, the nodes of the notes
'settings', 'settings/about', 'settings/about/version'; versions, dates and texts of the notes written here by hand.

Behaviour (the real code):
- TestNewsCases: the real QENews over a real SimpleConfig (its config file in a temporary directory, read back from
  the disk) and a temporary notes directory with 1.0.1, 1.0.2, 1.0.3; every row of the table of design 4.6 is a cell:
  fresh install, update from a build without the mechanism, the same sheet again, 1.0.3 over a seen 1.0.1 with 1.0.2
  skipped, interrupted and come back, rolled back to 1.0.2, the same version installed again, data wiped, data moved
  to a phone with a newer version, the debug build's long press; plus a release build's long press, the sheet's
  language (its own file, en.txt for en_UK and for a language without a file), an unreadable file skipped, nothing
  written by a start or by a sheet shown again, a later news item of NEWS_ITEMS (design 4.2) lit and put out.
- TestStartOrder: the real ElectrumGui.__init__ (electrum/gui/qml/__init__.py) with the real ElectrumQmlApplication in a
  subprocess (offscreen Qt), its network, daemon, app controller and biometrics replaced by stubs and main.qml's loading
  by a recorder: when main.qml would be loaded, installed_from is already in the config file — the current version for
  a terms key 0 (fresh install), 1.0.0 for a terms key 1 (an update from a build without the mechanism); a second start
  after the terms were accepted keeps it; the context property News is the QENews that wrote it.
- TestReleaseNotesFormat / TestReleaseNotesRelease: the real check.py (its functions and its command line) on temporary
  trees: each rule of the format of design 8.2 refused alone, 500 characters accepted and 501 refused; the release
  check of design 8.6 names the version, the language and the reason; a version up to 1.0.0 has nothing to check.
- TestReleaseNotesOfTheTree: the tree's own notes pass the format check (the general run, design 8.6: format only),
  and the notes of 1.0.1 are complete (en.txt + one file per po language) and pass the release check (BR-348).
- TestReleaseApkNotesCount: the real contrib/platurum/build-release-apk.sh --verify-only (the stand-in docker of
  tests/test_android_release_id.py printing a recorded verification output, with release_note lines added here): a
  tree with release notes needs en.txt + one file per language of version 1.2.3 in the APK; a draft refuses.

Linters (they read product sources as text):
- TestFloorLinter: the four copies of the floor (qenews.py, check.py, release-tag.sh, build-release-apk.sh) say 1.0.0.
- TestStartOrderLinter: ElectrumQmlApplication.__init__ creates QENews right after QEConfig and before anything loads
  QML; ElectrumGui.__init__ makes the application before it calls _load_main_qml.
"""
import ast
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

from electrum.simple_config import SimpleConfig

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CHECK_PY = os.path.join(ROOT, 'contrib', 'platurum', 'release-notes', 'check.py')

CURRENT = '1.0.1'
NODES = ['settings', 'settings/about', 'settings/about/version']
NOTES = {
    '1.0.1': {'en': ['One', 'Two', 'Three'], 'ru_RU': ['Один', 'Два', 'Три']},
    '1.0.2': {'en': ['Four', 'Five', 'Six']},
    '1.0.3': {'en': ['Seven', 'Eight', 'Nine'], 'de_DE': ['Sieben', 'Acht', 'Neun']},
}


def write_notes(top, notes=NOTES):
    for v, langs in notes.items():
        os.makedirs(os.path.join(top, v), exist_ok=True)
        for lang, items in langs.items():
            with open(os.path.join(top, v, lang + '.txt'), 'w', encoding='utf-8', newline='\n') as f:
                f.write(''.join('• ' + i + '\n' for i in items))


def _load_check():
    import importlib.util
    spec = importlib.util.spec_from_file_location('release_notes_check', CHECK_PY)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class _NewsBase(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.notes = os.path.join(self.tmp, 'notes')
        write_notes(self.notes)
        self.data = os.path.join(self.tmp, 'data')
        os.makedirs(self.data)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def config(self, **keys):
        cfg = SimpleConfig({'electrum_path': self.data})
        for k, v in keys.items():
            cfg.set_key(k, v, save=True)
        return cfg

    def stored(self):
        """the news keys as the config file on the disk holds them (absent: None)"""
        with open(os.path.join(self.data, 'config'), encoding='utf-8') as f:
            d = json.load(f)
        return (d.get('platurum_news_installed_from'), d.get('platurum_news_seen'), d.get('platurum_whatsnew_from'))

    def news(self, cfg, current=CURRENT, debug=False, lang='en_UK', items=None):
        from electrum.gui.qml.qenews import QENews
        return QENews(cfg, current_version=current, notes_dir=self.notes, debug_build=debug, language=lang,
                      items=items)

    def shown(self, news):
        return [n['version'] for n in news.notes()]


class TestNewsCases(_NewsBase):
    """behaviour: the rows of design 4.6, the real QENews and SimpleConfig, the config file read back"""

    def test_fresh_install(self):
        cfg = self.config(platurum_terms_of_use_accepted=0)
        news = self.news(cfg)
        self.assertEqual(self.stored(), ('1.0.1', None, None))
        self.assertEqual(news.lit, [])
        self.assertEqual(self.shown(news), ['1.0.1'])  # 6.3: the newest version up to the current one
        news.markSeen('whatsnew')
        self.assertEqual(self.stored(), ('1.0.1', None, None))  # nothing new: nothing written

    def test_update_from_a_build_without_the_mechanism(self):
        cfg = self.config(platurum_terms_of_use_accepted=1)
        news = self.news(cfg)
        self.assertEqual(self.stored(), ('1.0.0', None, None))
        self.assertEqual(news.lit, NODES)
        self.assertEqual(self.shown(news), ['1.0.1'])
        self.assertEqual(news.notes(), [{'version': '1.0.1', 'items': ['One', 'Two', 'Three']}])
        news.markSeen('whatsnew')
        self.assertEqual(self.stored(), ('1.0.0', {'whatsnew': '1.0.1'}, '1.0.0'))
        self.assertEqual(news.lit, [])

    def test_the_same_sheet_again_writes_nothing(self):
        cfg = self.config(platurum_terms_of_use_accepted=1)
        news = self.news(cfg)
        news.markSeen('whatsnew')
        with open(os.path.join(self.data, 'config'), 'rb') as f:
            before = f.read()
        self.assertEqual(self.shown(news), ['1.0.1'])  # the same span
        news.markSeen('whatsnew')
        with open(os.path.join(self.data, 'config'), 'rb') as f:
            self.assertEqual(f.read(), before)
        # a restart: nothing written either, the dots stay out
        again = self.news(self.config())
        with open(os.path.join(self.data, 'config'), 'rb') as f:
            self.assertEqual(f.read(), before)
        self.assertEqual(again.lit, [])

    def test_seen_1_0_1_then_1_0_3_with_1_0_2_skipped(self):
        cfg = self.config(platurum_terms_of_use_accepted=1, platurum_news_installed_from='1.0.0',
                          platurum_news_seen={'whatsnew': '1.0.1'}, platurum_whatsnew_from='1.0.0')
        news = self.news(cfg, current='1.0.3')
        self.assertEqual(news.lit, NODES)
        self.assertEqual(self.shown(news), ['1.0.3', '1.0.2'])  # newest first, the seen 1.0.1 not again
        news.markSeen('whatsnew')
        self.assertEqual(self.stored(), ('1.0.0', {'whatsnew': '1.0.3'}, '1.0.1'))
        self.assertEqual(news.lit, [])

    def test_interrupted_and_come_back_finds_the_same_span(self):
        cfg = self.config(platurum_terms_of_use_accepted=1, platurum_news_installed_from='1.0.0',
                          platurum_news_seen={'whatsnew': '1.0.3'}, platurum_whatsnew_from='1.0.1')
        news = self.news(cfg, current='1.0.3')
        self.assertEqual(news.lit, [])
        self.assertEqual(self.shown(news), ['1.0.3', '1.0.2'])

    def test_rolled_back_to_1_0_2(self):
        cfg = self.config(platurum_terms_of_use_accepted=1, platurum_news_installed_from='1.0.0',
                          platurum_news_seen={'whatsnew': '1.0.3'}, platurum_whatsnew_from='1.0.1')
        news = self.news(cfg, current='1.0.2')
        self.assertEqual(news.lit, [])
        self.assertEqual(self.shown(news), ['1.0.2'])  # the span cut at the current version
        news.markSeen('whatsnew')
        self.assertEqual(self.stored(), ('1.0.0', {'whatsnew': '1.0.3'}, '1.0.1'))  # never lowered

    def test_the_same_version_installed_again(self):
        cfg = self.config(platurum_terms_of_use_accepted=1, platurum_news_installed_from='1.0.0',
                          platurum_news_seen={'whatsnew': '1.0.1'}, platurum_whatsnew_from='1.0.0')
        news = self.news(cfg)
        self.assertEqual(news.lit, [])
        self.assertEqual(self.shown(news), ['1.0.1'])

    def test_data_wiped_is_a_fresh_install(self):
        news = self.news(self.config())  # no key at all: the terms key reads 0
        self.assertEqual(self.stored(), ('1.0.1', None, None))
        self.assertEqual(news.lit, [])

    def test_data_moved_to_a_phone_with_a_newer_version(self):
        cfg = self.config(platurum_terms_of_use_accepted=1, platurum_news_installed_from='1.0.0',
                          platurum_news_seen={'whatsnew': '1.0.1'}, platurum_whatsnew_from='1.0.0')
        news = self.news(cfg, current='1.0.2')
        self.assertEqual(news.lit, NODES)
        self.assertEqual(self.shown(news), ['1.0.2'])

    def test_debug_build_long_press_brings_the_dots_back(self):
        cfg = self.config(platurum_terms_of_use_accepted=1)
        news = self.news(cfg, debug=True)
        news.markSeen('whatsnew')
        self.assertEqual(news.lit, [])
        fired = []
        news.litChanged.connect(lambda: fired.append(1))
        self.assertTrue(news.canResetForTest)
        news.resetForTest()
        self.assertEqual(self.stored(), ('1.0.0', None, None))  # news_seen and "shown from" erased
        self.assertEqual(news.lit, NODES)
        self.assertEqual(fired, [1])
        self.assertEqual(self.shown(news), ['1.0.1'])

    def test_release_build_long_press_does_nothing(self):
        cfg = self.config(platurum_terms_of_use_accepted=1)
        news = self.news(cfg, debug=False)
        news.markSeen('whatsnew')
        self.assertFalse(news.canResetForTest)
        news.resetForTest()
        self.assertEqual(self.stored(), ('1.0.0', {'whatsnew': '1.0.1'}, '1.0.0'))
        self.assertEqual(news.lit, [])

    def test_installed_from_is_written_once(self):
        cfg = self.config(platurum_terms_of_use_accepted=0)
        self.news(cfg)
        cfg.set_key('platurum_terms_of_use_accepted', 1, save=True)  # main.qml, after the terms
        news = self.news(self.config(), current='1.0.2')
        self.assertEqual(self.stored()[0], '1.0.1')
        self.assertEqual(news.lit, NODES)  # 1.0.2 is new to an install of 1.0.1

    def test_the_language_of_the_sheet(self):
        cfg = self.config(platurum_terms_of_use_accepted=1, platurum_news_installed_from='1.0.0')
        for lang, items in (('ru_RU', ['Один', 'Два', 'Три']), ('en_UK', ['One', 'Two', 'Three']),
                            ('fr_FR', ['One', 'Two', 'Three'])):
            with self.subTest(lang=lang):
                self.assertEqual(self.news(cfg, lang=lang).notes(), [{'version': '1.0.1', 'items': items}])
        both = self.news(cfg, current='1.0.3', lang='de_DE').notes()
        self.assertEqual(both, [{'version': '1.0.3', 'items': ['Sieben', 'Acht', 'Neun']},
                                {'version': '1.0.2', 'items': ['Four', 'Five', 'Six']},
                                {'version': '1.0.1', 'items': ['One', 'Two', 'Three']}])

    def test_an_unreadable_file_is_skipped(self):
        with open(os.path.join(self.notes, '1.0.2', 'en.txt'), 'wb') as f:
            f.write(b'\xff\xfe not utf-8\n')
        cfg = self.config(platurum_terms_of_use_accepted=1, platurum_news_installed_from='1.0.0')
        news = self.news(cfg, current='1.0.3')
        self.assertEqual([n['version'] for n in news.notes()], ['1.0.3', '1.0.1'])

    def test_no_notes_at_all(self):
        shutil.rmtree(self.notes)
        news = self.news(self.config(platurum_terms_of_use_accepted=1))
        self.assertFalse(news.hasNotes)
        self.assertEqual(news.lit, [])
        self.assertEqual(news.notes(), [])

    def test_versions_up_to_the_floor_and_above_the_current_are_not_notes(self):
        write_notes(self.notes, {'1.0.0': {'en': ['Old', 'Old', 'Old']}, '0.9.0': {'en': ['A', 'B', 'C']}})
        cfg = self.config(platurum_terms_of_use_accepted=1)
        news = self.news(cfg, current='1.0.2')
        self.assertEqual(self.shown(news), ['1.0.2', '1.0.1'])

    def test_a_later_news_item(self):
        from electrum.gui.qml.qenews import NewsItem
        items = [NewsItem('swap', 'settings/lightning/swap', '1.0.2')]
        cfg = self.config(platurum_terms_of_use_accepted=1, platurum_news_installed_from='1.0.0',
                          platurum_news_seen={'whatsnew': '1.0.2'})
        news = self.news(cfg, current='1.0.2', items=items)
        self.assertEqual(news.lit, ['settings', 'settings/lightning', 'settings/lightning/swap'])
        news.markSeen('swap')
        self.assertEqual(self.stored()[1], {'whatsnew': '1.0.2', 'swap': '1.0.2'})
        self.assertEqual(news.lit, [])
        # an install made with the item's version or later never sees it
        fresh = self.news(self.config(platurum_news_installed_from='1.0.2', platurum_news_seen=None),
                          current='1.0.3', items=items)
        self.assertEqual(fresh.lit, NODES)  # only the notes of 1.0.3


_START = r'''
import json, os, sys
sys.path.insert(0, sys.argv[1])
args = json.loads(sys.argv[2])
os.environ['QT_QPA_PLATFORM'] = 'offscreen'
from PyQt6.QtCore import QObject
from electrum.simple_config import SimpleConfig
from electrum.gui.qml import qeapp
import electrum.gui.qml as qml


class Stub(QObject):
    def __init__(self, *a, **k):
        super().__init__()
    def crash(self, *a):
        pass


for name in ('QENetwork', 'QEDaemon', 'QEAppController', 'QEBiometrics'):
    setattr(qeapp, name, Stub)
qml.Exception_Hook.maybe_setup = staticmethod(lambda **k: None)
qml.run_hook = lambda *a, **k: None
qml.ElectrumGui._watch_launch_splash = lambda self: None
seen = {}


def recorder(self):
    with open(os.path.join(args['data'], 'config'), encoding='utf-8') as f:
        d = json.load(f)
    news = self.app.context.contextProperty('News')
    seen.update(installed_from=d.get('platurum_news_installed_from'), roots=len(self.app.engine.rootObjects()),
                news=type(news).__name__, news_is_app_news=news is self.app.news, lit=news.lit)


qml.ElectrumGui._load_main_qml = recorder


class Plugins:
    def load_plugin_by_name(self, name):
        pass


class Daemon:
    network = None


config = SimpleConfig({'electrum_path': args['data']})
config.set_key('platurum_terms_of_use_accepted', args['terms'], save=True)
qml.ElectrumGui(config, Daemon(), Plugins())
print('JSON ' + json.dumps(seen), flush=True)
os._exit(0)
'''


class TestStartOrder(unittest.TestCase):
    """behaviour: the real ElectrumGui.__init__ and ElectrumQmlApplication.__init__ (stubs for network, daemon, app
    controller and biometrics; main.qml's loading replaced by a recorder)"""

    def start(self, data, terms):
        env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
        proc = subprocess.run([sys.executable, '-c', _START, ROOT, json.dumps({'data': data, 'terms': terms})],
                              capture_output=True, text=True, env=env, timeout=180)
        lines = [x for x in proc.stdout.splitlines() if x.startswith('JSON ')]
        if not lines:
            raise AssertionError(f'start failed (exit {proc.returncode}): {proc.stdout[-2000:]} {proc.stderr[-3000:]}')
        return json.loads(lines[-1][5:])

    def test_installed_from_is_in_the_config_before_main_qml(self):
        with tempfile.TemporaryDirectory() as tmp:
            fresh = self.start(os.path.join(tmp, 'fresh'), 0)
            self.assertEqual(fresh, {'installed_from': '1.0.1', 'roots': 0, 'news': 'QENews',
                                     'news_is_app_news': True, 'lit': []})
            update = self.start(os.path.join(tmp, 'update'), 1)
            self.assertEqual(update['installed_from'], '1.0.0')
            self.assertEqual(update['roots'], 0)
            self.assertEqual(update['lit'], NODES)  # the tree's own notes of 1.0.1 (contrib/platurum/release-notes)
            # the fresh install accepted the terms (main.qml writes the key) and starts again: still 1.0.1
            again = self.start(os.path.join(tmp, 'fresh'), 1)
            self.assertEqual(again['installed_from'], '1.0.1')
            self.assertEqual(again['lit'], [])


def _tree(tmp, langs=('de_DE', 'fr_FR', 'ru_RU')):
    po = os.path.join(tmp, 'contrib', 'platurum', 'locale', 'po')
    os.makedirs(po)
    for lang in langs:
        open(os.path.join(po, lang + '.po'), 'w').close()
    notes = os.path.join(tmp, 'contrib', 'platurum', 'release-notes')
    os.makedirs(notes)
    return notes


def _write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'wb') as f:
        f.write(text.encode('utf-8') if isinstance(text, str) else text)


GOOD = '• One thing.\n• Another thing.\n• A third thing.\n'


class TestReleaseNotesFormat(unittest.TestCase):
    """behaviour: check.py's file_errors and its general run (no --release)"""

    @classmethod
    def setUpClass(cls):
        cls.mod = _load_check()

    def errors(self, text):
        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, 'en.txt')
            _write(p, text)
            return self.mod.file_errors(p)

    def test_a_good_file(self):
        self.assertEqual(self.errors(GOOD), [])

    def test_each_rule_alone(self):
        cases = (
            (GOOD.replace('\n', '\r\n'), ['a CR line end (LF only)']),
            (GOOD[:-1], ['no line end after the last item']),
            (GOOD.replace('\n', '\n\n', 1), ['an empty line']),
            ('• One.\n• Two.\n', ['2 items (3 to 7)']),
            (''.join('• Item %d.\n' % i for i in range(8)), ['8 items (3 to 7)']),
            (GOOD.replace('• Another', '- Another'), ['a line that is not "• item": \'- Another thing.\'']),
            (GOOD.replace('• Another', '•  Another'), ['a line that is not "• item": \'•  Another thing.\'']),
            (GOOD.replace('Another thing.', 'Another • thing.'), ['two items on one line: \'• Another • thing.\'']),
            (GOOD.replace('Another thing.', 'See <b>this</b>.'), ['markup: \'• See <b>this</b>.\'']),
            (GOOD.replace('Another thing.', 'A **bold** word.'), ['markup: \'• A **bold** word.\'']),
            (GOOD.replace('Another thing.', 'Read https://example.org now.'),
             ['a link: \'• Read https://example.org now.\'']),
            (GOOD.replace('Another thing.', 'A new look \U0001F389'), ['an emoji: \'• A new look \U0001F389\'']),
            (b'\xef\xbb\xbf' + GOOD.encode(), ['a byte order mark', 'a line that is not "• item": \'\\ufeff• One thing.\'']),
            (b'\xff' + GOOD.encode(), ['not UTF-8']),
        )
        for text, want in cases:
            with self.subTest(text=text[:30]):
                self.assertEqual(self.errors(text), want)

    def test_500_characters_and_501(self):
        # 5 lines: "• " (2) + 95 letters + "\n" between them: 5 * 97 + 4 = 489; the first line made longer by 11 -> 500
        lines = ['• ' + 'a' * 95] * 5
        lines[0] = '• ' + 'a' * 106
        text = '\n'.join(lines) + '\n'
        self.assertEqual(len(text) - 1, 500)
        self.assertEqual(self.errors(text), [])
        lines[0] = '• ' + 'a' * 107
        self.assertEqual(self.errors('\n'.join(lines) + '\n'), ['501 characters (500 at most)'])
        # code points, not bytes: 500 Cyrillic letters are 500 characters
        lines = ['• ' + 'ж' * 95] * 4 + ['• ' + 'ж' * 106]
        self.assertEqual(self.errors('\n'.join(lines) + '\n'), [])

    def test_the_general_run_accepts_a_draft_and_refuses_a_bad_tree(self):
        with tempfile.TemporaryDirectory() as tmp:
            notes = _tree(tmp)
            _write(os.path.join(notes, '1.0.1', 'en.txt'), GOOD)
            _write(os.path.join(notes, '1.0.1', 'ru_RU.txt'), GOOD)
            self.assertEqual(self.mod.check(tmp), [])
            r = subprocess.run([sys.executable, '-I', CHECK_PY, '--root', tmp], capture_output=True, text=True,
                               timeout=60)
            self.assertEqual((r.returncode, r.stdout), (0, 'release notes: format: ok\n'))
            _write(os.path.join(notes, '1.0.2', 'ru_RU.txt'), GOOD)        # no en.txt
            _write(os.path.join(notes, '1.0.1', 'xx_XX.txt'), GOOD)        # not a language of po
            _write(os.path.join(notes, '1.0.0', 'en.txt'), GOOD)           # up to the floor
            _write(os.path.join(notes, 'next', 'en.txt'), GOOD)            # not a version
            _write(os.path.join(notes, '1.0.3', 'en.txt'), GOOD[:-1])      # a format error
            self.assertEqual(self.mod.check(tmp), [
                'refused: release notes of 1.0.0: a version up to 1.0.0 has no notes',
                'refused: release notes: next: not a version directory',
                'refused: release notes of 1.0.1: xx_XX.txt: not en.txt nor <language>.txt of locale/po',
                'refused: release notes of 1.0.2: no en.txt',
                'refused: release notes of 1.0.3: en: no line end after the last item'])
            r = subprocess.run([sys.executable, '-I', CHECK_PY, '--root', tmp], capture_output=True, text=True,
                               timeout=60)
            self.assertEqual(r.returncode, 1)
            self.assertEqual(len(r.stdout.splitlines()), 5)


class TestReleaseNotesRelease(unittest.TestCase):
    """behaviour: check.py --release (the release-tag check of design 8.6)"""

    def run_check(self, tmp, version):
        r = subprocess.run([sys.executable, '-I', CHECK_PY, '--root', tmp, '--release', version], capture_output=True,
                           text=True, timeout=60)
        return r.returncode, r.stdout

    def test_complete_notes_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            notes = _tree(tmp)
            for lang in ('en', 'de_DE', 'fr_FR', 'ru_RU'):
                _write(os.path.join(notes, '1.0.1', lang + '.txt'), GOOD)
            self.assertEqual(self.run_check(tmp, '1.0.1'), (0, 'release notes: release 1.0.1: ok\n'))

    def test_the_refusals_name_version_language_and_reason(self):
        with tempfile.TemporaryDirectory() as tmp:
            notes = _tree(tmp)
            for lang in ('en', 'ru_RU'):
                _write(os.path.join(notes, '1.0.1', lang + '.txt'), GOOD)
            self.assertEqual(self.run_check(tmp, '1.0.1'),
                             (1, 'refused: release notes of 1.0.1: missing de_DE, fr_FR\n'))
            self.assertEqual(self.run_check(tmp, '1.0.2'),
                             (1, 'refused: release notes of 1.0.2: no directory 1.0.2\n'
                                 'refused: release notes of 1.0.1: missing de_DE, fr_FR\n'))
            for lang in ('de_DE', 'fr_FR'):
                _write(os.path.join(notes, '1.0.1', lang + '.txt'), GOOD)
            _write(os.path.join(notes, '1.0.1', 'de_DE.txt'), '• ' + 'x' * 510 + '\n• b\n• c\n')
            self.assertEqual(self.run_check(tmp, '1.0.1'),
                             (1, 'refused: release notes of 1.0.1: de_DE: 520 characters (500 at most)\n'))
            # a later version complete, an earlier one not: the earlier one is named
            _write(os.path.join(notes, '1.0.1', 'de_DE.txt'), GOOD)
            os.unlink(os.path.join(notes, '1.0.1', 'fr_FR.txt'))
            for lang in ('en', 'de_DE', 'fr_FR', 'ru_RU'):
                _write(os.path.join(notes, '1.0.2', lang + '.txt'), GOOD)
            self.assertEqual(self.run_check(tmp, '1.0.2'),
                             (1, 'refused: release notes of 1.0.1: missing fr_FR\n'))
            # versions above the tag's are not checked
            self.assertEqual(self.run_check(tmp, '1.0.1')[1], 'refused: release notes of 1.0.1: missing fr_FR\n')

    def test_up_to_the_floor_nothing_is_checked(self):
        with tempfile.TemporaryDirectory() as tmp:
            _tree(tmp)
            self.assertEqual(self.run_check(tmp, '1.0.0'), (0, 'release notes: release 1.0.0: ok\n'))
            self.assertEqual(self.run_check(tmp, '0.9.9'), (0, 'release notes: release 0.9.9: ok\n'))
            self.assertEqual(self.run_check(tmp, '1.0.1'), (1, 'refused: release notes of 1.0.1: no directory 1.0.1\n'))


class TestReleaseNotesOfTheTree(unittest.TestCase):
    """behaviour: the general run over the tree's own notes (format only, design 8.6)"""

    def test_the_tree(self):
        r = subprocess.run([sys.executable, '-I', CHECK_PY], capture_output=True, text=True, timeout=60)
        self.assertEqual((r.returncode, r.stdout), (0, 'release notes: format: ok\n'))
        # BR-348: the notes of 1.0.1 are complete — en.txt and one file per language of locale/po, and the release check passes
        po = os.path.join(ROOT, 'contrib', 'platurum', 'locale', 'po')
        langs = sorted(n[:-3] for n in os.listdir(po) if n.endswith('.po'))
        d = os.path.join(ROOT, 'contrib', 'platurum', 'release-notes', '1.0.1')
        self.assertEqual(sorted(os.listdir(d)), sorted(['en.txt'] + [lang + '.txt' for lang in langs]))
        r = subprocess.run([sys.executable, '-I', CHECK_PY, '--release', '1.0.1'], capture_output=True, text=True, timeout=60)
        self.assertEqual((r.returncode, r.stdout), (0, 'release notes: release 1.0.1: ok\n'))


class TestReleaseApkNotesCount(unittest.TestCase):
    """behaviour: the real build-release-apk.sh --verify-only, the stand-in docker of test_android_release_id"""

    def test_the_notes_of_the_version_are_counted(self):
        from tests.test_android_release_id import RELEASE_VERIFY_OUT, RELEASE_SCRIPT, _plain_path_bin, version_tree
        with tempfile.TemporaryDirectory() as tmp:
            tmp = os.path.realpath(tmp)
            bindir = _plain_path_bin(tmp, extra=('python3', 'find', 'wc', 'grep', 'id', 'basename'))
            with open(os.path.join(bindir, 'docker'), 'w', encoding='utf-8') as f:
                f.write('#!/bin/bash\ncase "$1" in\n    image) exit 0 ;;\n'
                        f'    run) cat "{tmp}/verify.out" ;;\n    *) exit 2 ;;\nesac\n')
            os.chmod(os.path.join(bindir, 'docker'), 0o755)
            tree = os.path.join(tmp, 'tree')
            version_tree(tree)  # version 1.2.3
            po = os.path.join(tree, 'contrib', 'platurum', 'locale', 'po')
            os.makedirs(po)
            for lang in ('de_DE', 'fr_FR', 'ru_RU'):
                open(os.path.join(po, lang + '.po'), 'w').close()
            os.makedirs(os.path.join(tree, 'contrib', 'platurum', 'release-notes', '1.2.3'))
            script = os.path.join(tree, 'contrib', 'platurum', 'build-release-apk.sh')
            shutil.copy(RELEASE_SCRIPT, script)
            subprocess.run(['git', 'init', '-q'], cwd=tree, check=True, capture_output=True, timeout=60)
            apk = os.path.join(tmp, 'apk', 'Platurum.apk')
            os.makedirs(os.path.dirname(apk))
            open(apk, 'w').close()
            older = ['release_note 1.2.2/%s.txt' % x for x in ('en', 'de_DE', 'fr_FR', 'ru_RU')]
            for langs, rc, stream, text in (
                    (('en', 'de_DE', 'fr_FR', 'ru_RU'), 0, 'stdout',
                     'build-release-apk: verify OK: app.platurum.wallet 1.2.3 (102033)\n'),
                    (('en', 'ru_RU'), 1, 'stderr', 'release notes of 1.2.3 in the APK: 2 files, expected 4 '
                                                    '(en.txt and one per language file)\n'),
                    ((), 1, 'stderr', 'release notes of 1.2.3 in the APK: 0 files, expected 4 '
                                      '(en.txt and one per language file)\n')):
                with self.subTest(langs=langs):
                    with open(os.path.join(tmp, 'verify.out'), 'w', encoding='utf-8') as f:
                        f.write(RELEASE_VERIFY_OUT.format(catalogs=3) + '### packaged release notes\n'
                                + ''.join(x + '\n' for x in older)
                                + ''.join('release_note 1.2.3/%s.txt\n' % x for x in langs))
                    r = subprocess.run(['bash', script, 'arm64-v8a', '--verify-only', apk], capture_output=True,
                                       text=True, timeout=60, env={'PATH': bindir, 'HOME': tmp})
                    self.assertEqual(rc, r.returncode, r.stderr)
                    self.assertTrue(getattr(r, stream).endswith(text), (r.stdout, r.stderr))


class TestFloorLinter(unittest.TestCase):
    """linter: the floor of the four places that carry it, read as text"""

    def test_one_floor(self):
        places = {
            'electrum/gui/qml/qenews.py': r"^WHATSNEW_FLOOR = '([0-9.]+)'$",
            'contrib/platurum/release-notes/check.py': r"^WHATSNEW_FLOOR = '([0-9.]+)'$",
            'contrib/platurum/release/release-tag.sh': r'^WHATSNEW_FLOOR=([0-9.]+)$',
            'contrib/platurum/build-release-apk.sh': r'^WHATSNEW_FLOOR=([0-9.]+)$',
        }
        found = {}
        for rel, rx in places.items():
            with open(os.path.join(ROOT, rel), encoding='utf-8') as f:
                found[rel] = re.findall(rx, f.read(), re.M)
        self.assertEqual(found, {rel: ['1.0.0'] for rel in places})


class TestStartOrderLinter(unittest.TestCase):
    """linter: the order of the start in qeapp.py and qml/__init__.py, read as text (ast)"""

    def _calls(self, rel, cls, func='__init__'):
        with open(os.path.join(ROOT, rel), encoding='utf-8') as f:
            tree = ast.parse(f.read())
        node = next(n for n in ast.walk(tree) if isinstance(n, ast.ClassDef) and n.name == cls)
        init = next(n for n in node.body if isinstance(n, ast.FunctionDef) and n.name == func)
        out = []
        for stmt in init.body:
            for n in ast.walk(stmt):
                if isinstance(n, ast.Call):
                    f = n.func
                    out.append(f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else '?')
        return out

    def test_qenews_right_after_qeconfig(self):
        calls = self._calls('electrum/gui/qml/qeapp.py', 'ElectrumQmlApplication')
        i = calls.index('QEConfig')
        self.assertEqual(calls[i + 1], 'QENews')
        self.assertNotIn('load', calls)

    def test_the_application_before_main_qml(self):
        calls = self._calls('electrum/gui/qml/__init__.py', 'ElectrumGui')
        self.assertLess(calls.index('ElectrumQmlApplication'), calls.index('_load_main_qml'))
