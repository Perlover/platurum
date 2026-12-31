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
- TestEarlierVersions (BR-263, design 6.3): the real QENews.earlier(below, n) and hasEarlier(below) — the button
  "Earlier versions" of the sheet: 1.0.2 over a seen 1.0.1 gives 1.0.1 and then nothing; eight invented versions are
  given five at a time, newest first; the same on a repeat show and on a fresh install; the config file is the same
  byte for byte and no dot changes, with the dots lit and with them out; the app's language, an unreadable file
  skipped, nothing above the current version or up to the floor, a bad argument gives nothing; no button
  (hasEarlier false) when the only older version's notes cannot be read.
- TestStartOrder: the real ElectrumGui.__init__ (electrum/gui/qml/__init__.py) with the real ElectrumQmlApplication in a
  subprocess (offscreen Qt), its network, daemon, app controller and biometrics replaced by stubs and main.qml's loading
  by a recorder: when main.qml would be loaded, installed_from is already in the config file — the current version for
  a terms key 0 (fresh install), 1.0.0 for a terms key 1 (an update from a build without the mechanism); a second start
  after the terms were accepted keeps it; the context property News is the QENews that wrote it.
- TestReleaseNotesFormat / TestReleaseNotesRelease: the real check.py (its functions and its command line) on temporary
  trees: each rule of the format of design 8.2 refused alone, 500 characters accepted and 501 refused; the release
  check of design 8.6 names the version, the language and the reason; a version up to 1.0.0 has nothing to check;
  BR-761: a two-digit patch number is newer than a one-digit one (1.4.10 after 1.4.9);
  BR-257: invisible characters inside a line are refused by code point (ZWNJ and the no-break space allowed), and a
  language file with more or fewer items than en.txt of its version is refused, named; BR-576: a translator's
  placeholder left in a line (U+237D for the no-break space, ‹Z› for ZWNJ) is refused, ‹ and › alone are not.
- TestReleaseNotesOfTheTree: the tree's own notes pass the format check (the general run, design 8.6: format only),
  and the notes of 1.0.1 are complete (en.txt + one file per po language) and pass the release check (BR-348); so do
  the notes of 1.0.2 (BR-257), of 1.0.3 (BR-414), of 1.0.4 (BR-494), of 1.1.0 (track notes-110), of 1.1.1 (BR-551),
  of 1.1.2 (BR-575), of 1.2.0 (BR-587), of 1.2.1 (BR-604), of 1.3.0 (BR-609), of 1.3.1 (BR-628), of 1.4.0
  (BR-634), of 1.4.1 (BR-661), of 1.4.2 (BR-674), of 1.4.3 (BR-678), of 1.4.4 (BR-686), of 1.4.5
  (BR-693), of 1.4.6 (BR-706), of 1.4.7 (BR-719), of 1.4.8 (BR-730), of 1.4.9 (BR-741),
  of 1.4.10 (BR-761), of 1.4.11 (BR-774), of 1.4.12 (BR-788), of 1.4.13 (BR-815), of
  1.4.14 (BR-849), of 1.4.15 (BR-868) and of 1.4.16 (BR-881).
- TestTheTreesVersion (BR-378, BR-414, BR-494, notes-110, BR-551, BR-575, BR-587, BR-604, BR-609, BR-628, BR-634,
  BR-661, BR-674, BR-678, BR-686, BR-693, BR-706, BR-719, BR-730, BR-741, BR-761, BR-774, BR-788, BR-815, BR-849,
  BR-868, BR-881): the real QENews with the tree's own version and notes (nothing passed in) takes 1.4.16 as current:
  after 1.4.15 was seen the dots are lit and the sheet shows 1.4.16 with its lines in en and ru as the cell writes them,
  1.4.15 below behind "Earlier versions"; after 1.4.14, 1.4.13, 1.4.12, 1.4.11, 1.4.10, 1.4.9, 1.4.8, 1.4.7, 1.4.6,
  1.4.5, 1.4.4, 1.4.3, 1.4.2, 1.4.1, 1.4.0, 1.3.1, 1.3.0, 1.2.1 or 1.2.0 was seen it shows 1.4.16 and every version
  above the seen one, newest first, each with its lines as the cell writes them; after an older version was seen it
  shows 1.4.16 and every version above the seen one, newest first (seen 1.1.2, 1.1.1, 1.1.0, 1.0.4, 1.0.3, 1.0.2,
  1.0.1); a fresh install starts at 1.4.16.
  BR-263: the tree's notes give the button
  "Earlier versions" every version
  below the shown one down to 1.0.1, newest first, and nothing below 1.0.1. (The
  cells above pass CURRENT = 1.0.1 and temporary notes themselves: they do not depend on the tree's version.)
- TestReleaseApkNotesCount: the real contrib/platurum/build-release-apk.sh --verify-only (the stand-in docker of
  tests/test_android_release_id.py printing a recorded verification output, with release_note lines added here): a
  tree with release notes needs en.txt + one file per language of version 1.2.3 in the APK; a draft refuses.

Linters (they read product sources as text):
- TestTheTreesNotesLinter: the sheet of 1.4.16 shows the lines of the tree's en.txt and ru_RU.txt of 1.4.16 as written.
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


# eight invented versions, one item each (BR-263: more than 5 older than the newest, so the button stays after a tap)
MANY = {'1.0.%d' % k: {'en': ['Item of 1.0.%d' % k]} for k in range(1, 9)}


class TestEarlierVersions(_NewsBase):
    """behaviour (BR-263, design 6.3): QENews.earlier(below, n) — the next n older versions with notes below the lowest
    shown one, newest first — and hasEarlier(below); read only: the config file and the dots stay as they were"""

    def versions(self, notes):
        return [n['version'] for n in notes]

    def config_bytes(self):
        with open(os.path.join(self.data, 'config'), 'rb') as f:
            return f.read()

    def test_1_0_2_over_a_seen_1_0_1(self):
        # acceptance 1: the sheet shows 1.0.2; the button appends 1.0.1, then nothing older is left
        cfg = self.config(platurum_terms_of_use_accepted=1, platurum_news_installed_from='1.0.0',
                          platurum_news_seen={'whatsnew': '1.0.1'}, platurum_whatsnew_from='1.0.0')
        news = self.news(cfg, current='1.0.2')
        self.assertEqual(self.shown(news), ['1.0.2'])
        self.assertTrue(news.hasEarlier('1.0.2'))
        self.assertEqual(news.earlier('1.0.2', 5), [{'version': '1.0.1', 'items': ['One', 'Two', 'Three']}])
        self.assertFalse(news.hasEarlier('1.0.1'))
        self.assertEqual(news.earlier('1.0.1', 5), [])

    def test_five_at_a_time_while_older_ones_exist(self):
        # acceptance 2: 1.0.8 shown; a tap gives 1.0.7..1.0.3, the button stays; the next gives 1.0.2, 1.0.1, it goes
        shutil.rmtree(self.notes)
        write_notes(self.notes, MANY)
        cfg = self.config(platurum_terms_of_use_accepted=1, platurum_news_installed_from='1.0.0',
                          platurum_news_seen={'whatsnew': '1.0.7'}, platurum_whatsnew_from='1.0.0')
        news = self.news(cfg, current='1.0.8')
        self.assertEqual(self.shown(news), ['1.0.8'])
        first = news.earlier('1.0.8', 5)
        self.assertEqual(self.versions(first), ['1.0.7', '1.0.6', '1.0.5', '1.0.4', '1.0.3'])
        self.assertEqual(first[0]['items'], ['Item of 1.0.7'])
        self.assertTrue(news.hasEarlier('1.0.3'))
        self.assertEqual(news.earlier('1.0.3', 5), [{'version': '1.0.2', 'items': ['Item of 1.0.2']},
                                                    {'version': '1.0.1', 'items': ['Item of 1.0.1']}])
        self.assertFalse(news.hasEarlier('1.0.1'))
        self.assertEqual(self.versions(news.earlier('1.0.8', 2)), ['1.0.7', '1.0.6'])

    def test_repeat_show_and_fresh_install(self):
        # acceptance 3: the same rule with no dots — the same sheet again, and a fresh install of 1.0.2
        cfg = self.config(platurum_terms_of_use_accepted=1, platurum_news_installed_from='1.0.0',
                          platurum_news_seen={'whatsnew': '1.0.2'}, platurum_whatsnew_from='1.0.1')
        news = self.news(cfg, current='1.0.2')
        self.assertEqual(news.lit, [])
        self.assertEqual(self.shown(news), ['1.0.2'])
        self.assertEqual(self.versions(news.earlier('1.0.2', 5)), ['1.0.1'])
        shutil.rmtree(self.data)
        os.makedirs(self.data)
        fresh = self.news(self.config(platurum_terms_of_use_accepted=0), current='1.0.2')
        self.assertEqual(self.stored(), ('1.0.2', None, None))
        self.assertEqual(self.shown(fresh), ['1.0.2'])
        self.assertTrue(fresh.hasEarlier('1.0.2'))
        self.assertEqual(self.versions(fresh.earlier('1.0.2', 5)), ['1.0.1'])

    def test_read_only(self):
        # acceptance 4: with the dots lit and with them out, earlier/hasEarlier write nothing and change no dot
        cfg = self.config(platurum_terms_of_use_accepted=1, platurum_news_installed_from='1.0.0',
                          platurum_news_seen={'whatsnew': '1.0.1'}, platurum_whatsnew_from='1.0.0')
        news = self.news(cfg, current='1.0.3')
        fired = []
        news.litChanged.connect(lambda: fired.append(1))
        before = self.config_bytes()
        self.assertEqual(self.versions(news.earlier('1.0.2', 5)), ['1.0.1'])
        self.assertTrue(news.hasEarlier('1.0.2'))
        self.assertEqual(self.config_bytes(), before)
        self.assertEqual(news.lit, NODES)
        self.assertEqual(fired, [])
        news.markSeen('whatsnew')  # as without the button
        self.assertEqual(self.stored(), ('1.0.0', {'whatsnew': '1.0.3'}, '1.0.1'))
        after = self.config_bytes()
        self.assertEqual(self.versions(news.earlier('1.0.2', 5)), ['1.0.1'])
        self.assertFalse(news.hasEarlier('1.0.1'))
        self.assertEqual(self.config_bytes(), after)
        self.assertEqual(news.lit, [])
        self.assertEqual(fired, [1])  # only markSeen
        self.assertEqual(self.shown(news), ['1.0.3', '1.0.2'])  # the repeat show: the same span as before

    def test_language_unreadable_and_bounds(self):
        cfg = self.config(platurum_terms_of_use_accepted=1, platurum_news_installed_from='1.0.0')
        write_notes(self.notes, {'1.0.4': {'en': ['Ten', 'Eleven', 'Twelve']}})
        de = self.news(cfg, current='1.0.4', lang='de_DE')
        self.assertEqual(de.earlier('1.0.4', 5), [{'version': '1.0.3', 'items': ['Sieben', 'Acht', 'Neun']},
                                                  {'version': '1.0.2', 'items': ['Four', 'Five', 'Six']},
                                                  {'version': '1.0.1', 'items': ['One', 'Two', 'Three']}])
        with open(os.path.join(self.notes, '1.0.2', 'en.txt'), 'wb') as f:
            f.write(b'\xff\xfe not utf-8\n')
        news = self.news(cfg, current='1.0.3')
        self.assertEqual(self.versions(news.earlier('1.0.3', 1)), ['1.0.1'])   # 1.0.2 skipped, not counted
        self.assertTrue(news.hasEarlier('1.0.2'))
        # never above the current version, never up to the floor
        write_notes(self.notes, {'1.0.0': {'en': ['Old']}})
        news = self.news(cfg, current='1.0.3')
        self.assertEqual(self.versions(news.earlier('9.9.9', 5)), ['1.0.3', '1.0.1'])
        self.assertFalse(news.hasEarlier('1.0.1'))
        for below, n in (('', 5), ('not a version', 5), ('1.0.3', 0), ('1.0.3', -1)):
            with self.subTest(below=below, n=n):
                self.assertEqual(news.earlier(below, n), [])
        # the only version below 1.0.2 (1.0.1; 1.0.0 is the floor) with notes that cannot be read: no button either
        with open(os.path.join(self.notes, '1.0.1', 'en.txt'), 'wb') as f:
            f.write(b'\xff\xfe not utf-8\n')
        news = self.news(cfg, current='1.0.3')
        self.assertEqual(news.earlier('1.0.2', 5), [])
        self.assertFalse(news.hasEarlier('1.0.2'))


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
            self.assertEqual(fresh, {'installed_from': '1.4.16', 'roots': 0, 'news': 'QENews',
                                     'news_is_app_news': True, 'lit': []})
            update = self.start(os.path.join(tmp, 'update'), 1)
            self.assertEqual(update['installed_from'], '1.0.0')
            self.assertEqual(update['roots'], 0)
            self.assertEqual(update['lit'], NODES)  # the tree's own notes (contrib/platurum/release-notes)
            # the fresh install accepted the terms (main.qml writes the key) and starts again: still 1.4.16
            again = self.start(os.path.join(tmp, 'fresh'), 1)
            self.assertEqual(again['installed_from'], '1.4.16')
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
            # BR-741: 1 to 7 items; no item at all is refused, as an empty file and as one line end
            ('• One.\n', []),
            ('• One.\n• Two.\n', []),
            ('', ['no line end after the last item', 'an empty line', '0 items (1 to 7)']),
            ('\n', ['an empty line', '0 items (1 to 7)']),
            (''.join('• Item %d.\n' % i for i in range(7)), []),
            (''.join('• Item %d.\n' % i for i in range(8)), ['8 items (1 to 7)']),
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

    def test_invisible_characters_inside_a_line(self):
        # BR-257 b: control and format characters and the line/paragraph separators are refused inside a line, each named
        # by its code point; U+200C (ZWNJ, Persian spelling) and the no-break space U+00A0 are allowed; U+200D (ZWJ) is
        # refused by this rule itself, alone as inside an emoji
        line = '• Another thing.'
        cases = (
            ('\u202e', "a control character U+202E: '• Another\\u202e thing.'"),   # RIGHT-TO-LEFT OVERRIDE
            ('\u2028', "a control character U+2028: '• Another\\u2028 thing.'"),   # LINE SEPARATOR
            ('\u2029', "a control character U+2029: '• Another\\u2029 thing.'"),   # PARAGRAPH SEPARATOR
            ('\u200f', "a control character U+200F: '• Another\\u200f thing.'"),   # RIGHT-TO-LEFT MARK
            ('\u2066', "a control character U+2066: '• Another\\u2066 thing.'"),   # LEFT-TO-RIGHT ISOLATE
            ('\u061c', "a control character U+061C: '• Another\\u061c thing.'"),   # ARABIC LETTER MARK
            ('\u00ad', "a control character U+00AD: '• Another\\xad thing.'"),     # SOFT HYPHEN
            ('\u200b', "a control character U+200B: '• Another\\u200b thing.'"),   # ZERO WIDTH SPACE
            ('\u200d', "a control character U+200D: '• Another\\u200d thing.'"),   # ZERO WIDTH JOINER, no emoji
            ('\x85', "a control character U+0085: '• Another\\x85 thing.'"),       # NEXT LINE (C1)
            ('\x0b', "a control character U+000B: '• Another\\x0b thing.'"),       # LINE TABULATION (C0)
        )
        for ch, want in cases:
            with self.subTest(ch='U+%04X' % ord(ch)):
                self.assertEqual(self.errors(GOOD.replace(line, '• Another' + ch + ' thing.')), [want])
        # two in one line: named once each, in the order they appear
        self.assertEqual(self.errors(GOOD.replace(line, '• A\u2028no\u202ether\u2028 thing.')),
                         ["a control character U+2028, U+202E: '• A\\u2028no\\u202ether\\u2028 thing.'"])
        # an emoji sequence joined by U+200D: the joiner named by this rule, the pictographs by the emoji rule
        self.assertEqual(self.errors(GOOD.replace(line, '• A new look \U0001F469\u200d\U0001F4BB')),
                         ["a control character U+200D: '• A new look \U0001F469\\u200d\U0001F4BB'",
                          "an emoji: '• A new look \U0001F469\\u200d\U0001F4BB'"])
        # allowed: ZWNJ inside a Persian word, the no-break space
        self.assertEqual(self.errors(GOOD.replace(line, '• می\u200cشود.')), [])
        self.assertEqual(self.errors(GOOD.replace(line, '• Another\u00a0thing.')), [])

    def test_a_translator_placeholder_left_over(self):
        # BR-576: the placeholders the skill whats-new (step 6) tells translators to write — U+237D for a no-break space,
        # ‹Z› for ZWNJ — are refused when left in a line; ‹ and › on their own are quotation marks and pass
        line = '• Another thing.'
        cases = (
            ('• Another\u237dthing.', "a translator placeholder: '• Another\u237dthing.'"),
            ('• می‹Z›شود.', "a translator placeholder: '• می‹Z›شود.'"),
            ('• «\u237dHistorique\u237d»\u237d: une date.',
             "a translator placeholder: '• «\u237dHistorique\u237d»\u237d: une date.'"),
        )
        for text, want in cases:
            with self.subTest(text=text):
                self.assertEqual(self.errors(GOOD.replace(line, text)), [want])
        for text in ('• Il dit ‹ oui ›.', '• ‹Zürich› et ‹Z ›.', '• Another\u00a0thing.', '• می\u200cشود.'):
            with self.subTest(text=text):
                self.assertEqual(self.errors(GOOD.replace(line, text)), [])
        # the release check names the version, the language and the reason, and exits 1
        with tempfile.TemporaryDirectory() as tmp:
            notes = _tree(tmp)
            for lang in ('en', 'de_DE', 'fr_FR', 'ru_RU'):
                _write(os.path.join(notes, '1.0.2', lang + '.txt'), GOOD)
            _write(os.path.join(notes, '1.0.2', 'fr_FR.txt'), GOOD.replace(line, '• Une\u237dchose.'))
            r = subprocess.run([sys.executable, '-I', CHECK_PY, '--root', tmp, '--release', '1.0.2'], capture_output=True,
                               text=True, timeout=60)
            self.assertEqual((r.returncode, r.stdout),
                             (1, "refused: release notes of 1.0.2: fr_FR: a translator placeholder: '• Une\u237dchose.'\n"))

    def test_as_many_items_as_en(self):
        # BR-257 b: every language file of a version has as many items as en.txt (one line per change)
        four = '• One.\n• Two.\n• Three.\n• Four.\n'
        with tempfile.TemporaryDirectory() as tmp:
            notes = _tree(tmp)
            for lang in ('en', 'de_DE', 'fr_FR', 'ru_RU'):
                _write(os.path.join(notes, '1.0.2', lang + '.txt'), four)
            self.assertEqual(self.mod.check(tmp), [])
            _write(os.path.join(notes, '1.0.2', 'de_DE.txt'), '• Eins.\n• Zwei.\n• Drei.\n')      # one item fewer
            _write(os.path.join(notes, '1.0.2', 'fr_FR.txt'), four + '• Cinq.\n')                # one item more
            self.assertEqual(self.mod.check(tmp), [
                'refused: release notes of 1.0.2: de_DE: 3 items, en.txt has 4',
                'refused: release notes of 1.0.2: fr_FR: 5 items, en.txt has 4'])
            r = subprocess.run([sys.executable, '-I', CHECK_PY, '--root', tmp, '--release', '1.0.2'], capture_output=True,
                               text=True, timeout=60)
            self.assertEqual((r.returncode, r.stdout), (1, 'refused: release notes of 1.0.2: de_DE: 3 items, en.txt has 4\n'
                                                          'refused: release notes of 1.0.2: fr_FR: 5 items, en.txt has 4\n'))
            # a draft (en.txt and ru_RU.txt only) is held to the same count in the general run
            os.unlink(os.path.join(notes, '1.0.2', 'de_DE.txt'))
            os.unlink(os.path.join(notes, '1.0.2', 'fr_FR.txt'))
            _write(os.path.join(notes, '1.0.2', 'ru_RU.txt'), '• Один.\n• Два.\n• Три.\n')
            self.assertEqual(self.mod.check(tmp), ['refused: release notes of 1.0.2: ru_RU: 3 items, en.txt has 4'])
            # an en.txt that cannot be read gives no count to compare with: only its own refusal
            _write(os.path.join(notes, '1.0.2', 'en.txt'), b'\xff' + four.encode())
            self.assertEqual(self.mod.check(tmp), ['refused: release notes of 1.0.2: en: not UTF-8'])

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

    def test_a_two_digit_patch_is_newer_than_a_one_digit_one(self):
        # BR-761: 1.4.10 comes after 1.4.9 (as text it would come before it): its release check reads 1.4.9 too and names
        # it first, and the check of 1.4.9 does not read 1.4.10
        with tempfile.TemporaryDirectory() as tmp:
            notes = _tree(tmp)
            for version, langs in (('1.4.8', ('en', 'de_DE', 'fr_FR', 'ru_RU')), ('1.4.9', ('en', 'de_DE', 'ru_RU')),
                                   ('1.4.10', ('en', 'fr_FR', 'ru_RU'))):
                for lang in langs:
                    _write(os.path.join(notes, version, lang + '.txt'), GOOD)
            self.assertEqual(self.run_check(tmp, '1.4.10'),
                             (1, 'refused: release notes of 1.4.9: missing fr_FR\n'
                                 'refused: release notes of 1.4.10: missing de_DE\n'))
            self.assertEqual(self.run_check(tmp, '1.4.9'),
                             (1, 'refused: release notes of 1.4.9: missing fr_FR\n'))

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

    def test_the_notes_of_1_0_2(self):
        # BR-257 c: the notes of 1.0.2 are complete (en.txt + one file per po language) and pass the release check of
        # 1.0.2, which also checks 1.0.1 again and holds every language to the number of items of en.txt
        po = os.path.join(ROOT, 'contrib', 'platurum', 'locale', 'po')
        langs = sorted(n[:-3] for n in os.listdir(po) if n.endswith('.po'))
        d = os.path.join(ROOT, 'contrib', 'platurum', 'release-notes', '1.0.2')
        self.assertEqual(sorted(os.listdir(d)), sorted(['en.txt'] + [lang + '.txt' for lang in langs]))
        r = subprocess.run([sys.executable, '-I', CHECK_PY, '--release', '1.0.2'], capture_output=True, text=True, timeout=60)
        self.assertEqual((r.returncode, r.stdout), (0, 'release notes: release 1.0.2: ok\n'))

    def test_the_notes_of_1_0_3(self):
        # BR-414 b: the notes of 1.0.3 are complete (en.txt + one file per po language) and pass the release check of
        # 1.0.3, which also checks 1.0.1 and 1.0.2 again and holds every language to the number of items of en.txt
        po = os.path.join(ROOT, 'contrib', 'platurum', 'locale', 'po')
        langs = sorted(n[:-3] for n in os.listdir(po) if n.endswith('.po'))
        d = os.path.join(ROOT, 'contrib', 'platurum', 'release-notes', '1.0.3')
        self.assertEqual(sorted(os.listdir(d)), sorted(['en.txt'] + [lang + '.txt' for lang in langs]))
        r = subprocess.run([sys.executable, '-I', CHECK_PY, '--release', '1.0.3'], capture_output=True, text=True, timeout=60)
        self.assertEqual((r.returncode, r.stdout), (0, 'release notes: release 1.0.3: ok\n'))

    def test_the_notes_of_1_0_4(self):
        # BR-494: the notes of 1.0.4 are complete (en.txt + one file per po language) and pass the release check of
        # 1.0.4, which also checks 1.0.1 to 1.0.3 again and holds every language to the number of items of en.txt
        po = os.path.join(ROOT, 'contrib', 'platurum', 'locale', 'po')
        langs = sorted(n[:-3] for n in os.listdir(po) if n.endswith('.po'))
        d = os.path.join(ROOT, 'contrib', 'platurum', 'release-notes', '1.0.4')
        self.assertEqual(sorted(os.listdir(d)), sorted(['en.txt'] + [lang + '.txt' for lang in langs]))
        r = subprocess.run([sys.executable, '-I', CHECK_PY, '--release', '1.0.4'], capture_output=True, text=True, timeout=60)
        self.assertEqual((r.returncode, r.stdout), (0, 'release notes: release 1.0.4: ok\n'))

    def test_the_notes_of_1_1_0(self):
        # notes-110: the notes of 1.1.0 are complete (en.txt + one file per po language) and pass the release check of
        # 1.1.0, which also checks 1.0.1 to 1.0.4 again and holds every language to the number of items of en.txt
        po = os.path.join(ROOT, 'contrib', 'platurum', 'locale', 'po')
        langs = sorted(n[:-3] for n in os.listdir(po) if n.endswith('.po'))
        d = os.path.join(ROOT, 'contrib', 'platurum', 'release-notes', '1.1.0')
        self.assertEqual(sorted(os.listdir(d)), sorted(['en.txt'] + [lang + '.txt' for lang in langs]))
        r = subprocess.run([sys.executable, '-I', CHECK_PY, '--release', '1.1.0'], capture_output=True, text=True, timeout=60)
        self.assertEqual((r.returncode, r.stdout), (0, 'release notes: release 1.1.0: ok\n'))

    def test_the_notes_of_1_1_1(self):
        # BR-551: the notes of 1.1.1 are complete (en.txt + one file per po language) and pass the release check of
        # 1.1.1, which also checks 1.0.1 to 1.1.0 again and holds every language to the number of items of en.txt
        po = os.path.join(ROOT, 'contrib', 'platurum', 'locale', 'po')
        langs = sorted(n[:-3] for n in os.listdir(po) if n.endswith('.po'))
        d = os.path.join(ROOT, 'contrib', 'platurum', 'release-notes', '1.1.1')
        self.assertEqual(sorted(os.listdir(d)), sorted(['en.txt'] + [lang + '.txt' for lang in langs]))
        r = subprocess.run([sys.executable, '-I', CHECK_PY, '--release', '1.1.1'], capture_output=True, text=True, timeout=60)
        self.assertEqual((r.returncode, r.stdout), (0, 'release notes: release 1.1.1: ok\n'))

    def test_the_notes_of_1_1_2(self):
        # BR-575: the notes of 1.1.2 are complete (en.txt + one file per po language) and pass the release check of
        # 1.1.2, which also checks 1.0.1 to 1.1.1 again and holds every language to the number of items of en.txt
        po = os.path.join(ROOT, 'contrib', 'platurum', 'locale', 'po')
        langs = sorted(n[:-3] for n in os.listdir(po) if n.endswith('.po'))
        d = os.path.join(ROOT, 'contrib', 'platurum', 'release-notes', '1.1.2')
        self.assertEqual(sorted(os.listdir(d)), sorted(['en.txt'] + [lang + '.txt' for lang in langs]))
        r = subprocess.run([sys.executable, '-I', CHECK_PY, '--release', '1.1.2'], capture_output=True, text=True, timeout=60)
        self.assertEqual((r.returncode, r.stdout), (0, 'release notes: release 1.1.2: ok\n'))

    def test_the_notes_of_1_2_0(self):
        # BR-587: the notes of 1.2.0 are complete (en.txt + one file per po language) and pass the release check of
        # 1.2.0, which also checks 1.0.1 to 1.1.2 again and holds every language to the number of items of en.txt
        po = os.path.join(ROOT, 'contrib', 'platurum', 'locale', 'po')
        langs = sorted(n[:-3] for n in os.listdir(po) if n.endswith('.po'))
        d = os.path.join(ROOT, 'contrib', 'platurum', 'release-notes', '1.2.0')
        self.assertEqual(sorted(os.listdir(d)), sorted(['en.txt'] + [lang + '.txt' for lang in langs]))
        r = subprocess.run([sys.executable, '-I', CHECK_PY, '--release', '1.2.0'], capture_output=True, text=True, timeout=60)
        self.assertEqual((r.returncode, r.stdout), (0, 'release notes: release 1.2.0: ok\n'))

    def test_the_notes_of_1_2_1(self):
        # BR-604: the notes of 1.2.1 are complete (en.txt + one file per po language) and pass the release check of
        # 1.2.1, which also checks 1.0.1 to 1.2.0 again and holds every language to the number of items of en.txt
        po = os.path.join(ROOT, 'contrib', 'platurum', 'locale', 'po')
        langs = sorted(n[:-3] for n in os.listdir(po) if n.endswith('.po'))
        d = os.path.join(ROOT, 'contrib', 'platurum', 'release-notes', '1.2.1')
        self.assertEqual(sorted(os.listdir(d)), sorted(['en.txt'] + [lang + '.txt' for lang in langs]))
        r = subprocess.run([sys.executable, '-I', CHECK_PY, '--release', '1.2.1'], capture_output=True, text=True, timeout=60)
        self.assertEqual((r.returncode, r.stdout), (0, 'release notes: release 1.2.1: ok\n'))

    def test_the_notes_of_1_3_0(self):
        # BR-609: the notes of 1.3.0 are complete (en.txt + one file per po language) and pass the release check of
        # 1.3.0, which also checks 1.0.1 to 1.2.1 again and holds every language to the number of items of en.txt
        po = os.path.join(ROOT, 'contrib', 'platurum', 'locale', 'po')
        langs = sorted(n[:-3] for n in os.listdir(po) if n.endswith('.po'))
        d = os.path.join(ROOT, 'contrib', 'platurum', 'release-notes', '1.3.0')
        self.assertEqual(sorted(os.listdir(d)), sorted(['en.txt'] + [lang + '.txt' for lang in langs]))
        r = subprocess.run([sys.executable, '-I', CHECK_PY, '--release', '1.3.0'], capture_output=True, text=True, timeout=60)
        self.assertEqual((r.returncode, r.stdout), (0, 'release notes: release 1.3.0: ok\n'))

    def test_the_notes_of_1_3_1(self):
        # BR-628: the notes of 1.3.1 are complete (en.txt + one file per po language) and pass the release check of
        # 1.3.1, which also checks 1.0.1 to 1.3.0 again and holds every language to the number of items of en.txt
        po = os.path.join(ROOT, 'contrib', 'platurum', 'locale', 'po')
        langs = sorted(n[:-3] for n in os.listdir(po) if n.endswith('.po'))
        d = os.path.join(ROOT, 'contrib', 'platurum', 'release-notes', '1.3.1')
        self.assertEqual(sorted(os.listdir(d)), sorted(['en.txt'] + [lang + '.txt' for lang in langs]))
        r = subprocess.run([sys.executable, '-I', CHECK_PY, '--release', '1.3.1'], capture_output=True, text=True, timeout=60)
        self.assertEqual((r.returncode, r.stdout), (0, 'release notes: release 1.3.1: ok\n'))

    def test_the_notes_of_1_4_0(self):
        # BR-634: the notes of 1.4.0 are complete (en.txt + one file per po language) and pass the release check of
        # 1.4.0, which also checks 1.0.1 to 1.3.1 again and holds every language to the number of items of en.txt
        po = os.path.join(ROOT, 'contrib', 'platurum', 'locale', 'po')
        langs = sorted(n[:-3] for n in os.listdir(po) if n.endswith('.po'))
        d = os.path.join(ROOT, 'contrib', 'platurum', 'release-notes', '1.4.0')
        self.assertEqual(sorted(os.listdir(d)), sorted(['en.txt'] + [lang + '.txt' for lang in langs]))
        r = subprocess.run([sys.executable, '-I', CHECK_PY, '--release', '1.4.0'], capture_output=True, text=True, timeout=60)
        self.assertEqual((r.returncode, r.stdout), (0, 'release notes: release 1.4.0: ok\n'))

    def test_the_notes_of_1_4_1(self):
        # BR-661: the notes of 1.4.1 are complete (en.txt + one file per po language) and pass the release check of
        # 1.4.1, which also checks 1.0.1 to 1.4.0 again and holds every language to the number of items of en.txt
        po = os.path.join(ROOT, 'contrib', 'platurum', 'locale', 'po')
        langs = sorted(n[:-3] for n in os.listdir(po) if n.endswith('.po'))
        d = os.path.join(ROOT, 'contrib', 'platurum', 'release-notes', '1.4.1')
        self.assertEqual(sorted(os.listdir(d)), sorted(['en.txt'] + [lang + '.txt' for lang in langs]))
        r = subprocess.run([sys.executable, '-I', CHECK_PY, '--release', '1.4.1'], capture_output=True, text=True, timeout=60)
        self.assertEqual((r.returncode, r.stdout), (0, 'release notes: release 1.4.1: ok\n'))

    def test_the_notes_of_1_4_2(self):
        # BR-674: the notes of 1.4.2 are complete (en.txt + one file per po language) and pass the release check of
        # 1.4.2, which also checks 1.0.1 to 1.4.1 again and holds every language to the number of items of en.txt
        po = os.path.join(ROOT, 'contrib', 'platurum', 'locale', 'po')
        langs = sorted(n[:-3] for n in os.listdir(po) if n.endswith('.po'))
        d = os.path.join(ROOT, 'contrib', 'platurum', 'release-notes', '1.4.2')
        self.assertEqual(sorted(os.listdir(d)), sorted(['en.txt'] + [lang + '.txt' for lang in langs]))
        r = subprocess.run([sys.executable, '-I', CHECK_PY, '--release', '1.4.2'], capture_output=True, text=True, timeout=60)
        self.assertEqual((r.returncode, r.stdout), (0, 'release notes: release 1.4.2: ok\n'))

    def test_the_notes_of_1_4_3(self):
        # BR-678: the notes of 1.4.3 are complete (en.txt + one file per po language) and pass the release check of
        # 1.4.3, which also checks 1.0.1 to 1.4.2 again and holds every language to the number of items of en.txt
        po = os.path.join(ROOT, 'contrib', 'platurum', 'locale', 'po')
        langs = sorted(n[:-3] for n in os.listdir(po) if n.endswith('.po'))
        d = os.path.join(ROOT, 'contrib', 'platurum', 'release-notes', '1.4.3')
        self.assertEqual(sorted(os.listdir(d)), sorted(['en.txt'] + [lang + '.txt' for lang in langs]))
        r = subprocess.run([sys.executable, '-I', CHECK_PY, '--release', '1.4.3'], capture_output=True, text=True, timeout=60)
        self.assertEqual((r.returncode, r.stdout), (0, 'release notes: release 1.4.3: ok\n'))

    def test_the_notes_of_1_4_4(self):
        # BR-686: the notes of 1.4.4 are complete (en.txt + one file per po language) and pass the release check of
        # 1.4.4, which also checks 1.0.1 to 1.4.3 again and holds every language to the number of items of en.txt
        po = os.path.join(ROOT, 'contrib', 'platurum', 'locale', 'po')
        langs = sorted(n[:-3] for n in os.listdir(po) if n.endswith('.po'))
        d = os.path.join(ROOT, 'contrib', 'platurum', 'release-notes', '1.4.4')
        self.assertEqual(sorted(os.listdir(d)), sorted(['en.txt'] + [lang + '.txt' for lang in langs]))
        r = subprocess.run([sys.executable, '-I', CHECK_PY, '--release', '1.4.4'], capture_output=True, text=True, timeout=60)
        self.assertEqual((r.returncode, r.stdout), (0, 'release notes: release 1.4.4: ok\n'))

    def test_the_notes_of_1_4_5(self):
        # BR-693: the notes of 1.4.5 are complete (en.txt + one file per po language) and pass the release check of
        # 1.4.5, which also checks 1.0.1 to 1.4.4 again and holds every language to the number of items of en.txt
        po = os.path.join(ROOT, 'contrib', 'platurum', 'locale', 'po')
        langs = sorted(n[:-3] for n in os.listdir(po) if n.endswith('.po'))
        d = os.path.join(ROOT, 'contrib', 'platurum', 'release-notes', '1.4.5')
        self.assertEqual(sorted(os.listdir(d)), sorted(['en.txt'] + [lang + '.txt' for lang in langs]))
        r = subprocess.run([sys.executable, '-I', CHECK_PY, '--release', '1.4.5'], capture_output=True, text=True, timeout=60)
        self.assertEqual((r.returncode, r.stdout), (0, 'release notes: release 1.4.5: ok\n'))

    def test_the_notes_of_1_4_6(self):
        # BR-706: the notes of 1.4.6 are complete (en.txt + one file per po language) and pass the release check of
        # 1.4.6, which also checks 1.0.1 to 1.4.5 again and holds every language to the number of items of en.txt
        po = os.path.join(ROOT, 'contrib', 'platurum', 'locale', 'po')
        langs = sorted(n[:-3] for n in os.listdir(po) if n.endswith('.po'))
        d = os.path.join(ROOT, 'contrib', 'platurum', 'release-notes', '1.4.6')
        self.assertEqual(sorted(os.listdir(d)), sorted(['en.txt'] + [lang + '.txt' for lang in langs]))
        r = subprocess.run([sys.executable, '-I', CHECK_PY, '--release', '1.4.6'], capture_output=True, text=True, timeout=60)
        self.assertEqual((r.returncode, r.stdout), (0, 'release notes: release 1.4.6: ok\n'))

    def test_the_notes_of_1_4_7(self):
        # BR-719: the notes of 1.4.7 are complete (en.txt + one file per po language) and pass the release check of
        # 1.4.7, which also checks 1.0.1 to 1.4.6 again and holds every language to the number of items of en.txt
        po = os.path.join(ROOT, 'contrib', 'platurum', 'locale', 'po')
        langs = sorted(n[:-3] for n in os.listdir(po) if n.endswith('.po'))
        d = os.path.join(ROOT, 'contrib', 'platurum', 'release-notes', '1.4.7')
        self.assertEqual(sorted(os.listdir(d)), sorted(['en.txt'] + [lang + '.txt' for lang in langs]))
        r = subprocess.run([sys.executable, '-I', CHECK_PY, '--release', '1.4.7'], capture_output=True, text=True, timeout=60)
        self.assertEqual((r.returncode, r.stdout), (0, 'release notes: release 1.4.7: ok\n'))

    def test_the_notes_of_1_4_8(self):
        # BR-730: the notes of 1.4.8 are complete (en.txt + one file per po language) and pass the release check of
        # 1.4.8, which also checks 1.0.1 to 1.4.7 again and holds every language to the number of items of en.txt
        po = os.path.join(ROOT, 'contrib', 'platurum', 'locale', 'po')
        langs = sorted(n[:-3] for n in os.listdir(po) if n.endswith('.po'))
        d = os.path.join(ROOT, 'contrib', 'platurum', 'release-notes', '1.4.8')
        self.assertEqual(sorted(os.listdir(d)), sorted(['en.txt'] + [lang + '.txt' for lang in langs]))
        r = subprocess.run([sys.executable, '-I', CHECK_PY, '--release', '1.4.8'], capture_output=True, text=True, timeout=60)
        self.assertEqual((r.returncode, r.stdout), (0, 'release notes: release 1.4.8: ok\n'))

    def test_the_notes_of_1_4_9(self):
        # BR-741: the notes of 1.4.9 are complete (en.txt + one file per po language) and pass the release check of
        # 1.4.9, which also checks 1.0.1 to 1.4.8 again and holds every language to the number of items of en.txt
        po = os.path.join(ROOT, 'contrib', 'platurum', 'locale', 'po')
        langs = sorted(n[:-3] for n in os.listdir(po) if n.endswith('.po'))
        d = os.path.join(ROOT, 'contrib', 'platurum', 'release-notes', '1.4.9')
        self.assertEqual(sorted(os.listdir(d)), sorted(['en.txt'] + [lang + '.txt' for lang in langs]))
        r = subprocess.run([sys.executable, '-I', CHECK_PY, '--release', '1.4.9'], capture_output=True, text=True, timeout=60)
        self.assertEqual((r.returncode, r.stdout), (0, 'release notes: release 1.4.9: ok\n'))

    def test_the_notes_of_1_4_10(self):
        # BR-761: the notes of 1.4.10 are complete (en.txt + one file per po language) and pass the release check of
        # 1.4.10, which also checks 1.0.1 to 1.4.9 again and holds every language to the number of items of en.txt
        po = os.path.join(ROOT, 'contrib', 'platurum', 'locale', 'po')
        langs = sorted(n[:-3] for n in os.listdir(po) if n.endswith('.po'))
        d = os.path.join(ROOT, 'contrib', 'platurum', 'release-notes', '1.4.10')
        self.assertEqual(sorted(os.listdir(d)), sorted(['en.txt'] + [lang + '.txt' for lang in langs]))
        r = subprocess.run([sys.executable, '-I', CHECK_PY, '--release', '1.4.10'], capture_output=True, text=True,
                           timeout=60)
        self.assertEqual((r.returncode, r.stdout), (0, 'release notes: release 1.4.10: ok\n'))

    def test_the_notes_of_1_4_11(self):
        # BR-774: the notes of 1.4.11 are complete (en.txt + one file per po language) and pass the release check of
        # 1.4.11, which also checks 1.0.1 to 1.4.10 again and holds every language to the number of items of en.txt
        po = os.path.join(ROOT, 'contrib', 'platurum', 'locale', 'po')
        langs = sorted(n[:-3] for n in os.listdir(po) if n.endswith('.po'))
        d = os.path.join(ROOT, 'contrib', 'platurum', 'release-notes', '1.4.11')
        self.assertEqual(sorted(os.listdir(d)), sorted(['en.txt'] + [lang + '.txt' for lang in langs]))
        r = subprocess.run([sys.executable, '-I', CHECK_PY, '--release', '1.4.11'], capture_output=True, text=True,
                           timeout=60)
        self.assertEqual((r.returncode, r.stdout), (0, 'release notes: release 1.4.11: ok\n'))

    def test_the_notes_of_1_4_12(self):
        # BR-788: the notes of 1.4.12 are complete (en.txt + one file per po language) and pass the release check of
        # 1.4.12, which also checks 1.0.1 to 1.4.11 again and holds every language to the number of items of en.txt
        po = os.path.join(ROOT, 'contrib', 'platurum', 'locale', 'po')
        langs = sorted(n[:-3] for n in os.listdir(po) if n.endswith('.po'))
        d = os.path.join(ROOT, 'contrib', 'platurum', 'release-notes', '1.4.12')
        self.assertEqual(sorted(os.listdir(d)), sorted(['en.txt'] + [lang + '.txt' for lang in langs]))
        r = subprocess.run([sys.executable, '-I', CHECK_PY, '--release', '1.4.12'], capture_output=True, text=True,
                           timeout=60)
        self.assertEqual((r.returncode, r.stdout), (0, 'release notes: release 1.4.12: ok\n'))

    def test_the_notes_of_1_4_13(self):
        # BR-815: the notes of 1.4.13 are complete (en.txt + one file per po language) and pass the release check of
        # 1.4.13, which also checks 1.0.1 to 1.4.12 again and holds every language to the number of items of en.txt
        po = os.path.join(ROOT, 'contrib', 'platurum', 'locale', 'po')
        langs = sorted(n[:-3] for n in os.listdir(po) if n.endswith('.po'))
        d = os.path.join(ROOT, 'contrib', 'platurum', 'release-notes', '1.4.13')
        self.assertEqual(sorted(os.listdir(d)), sorted(['en.txt'] + [lang + '.txt' for lang in langs]))
        r = subprocess.run([sys.executable, '-I', CHECK_PY, '--release', '1.4.13'], capture_output=True, text=True,
                           timeout=60)
        self.assertEqual((r.returncode, r.stdout), (0, 'release notes: release 1.4.13: ok\n'))

    def test_the_notes_of_1_4_14(self):
        # BR-849: the notes of 1.4.14 are complete (en.txt + one file per po language) and pass the release check of
        # 1.4.14, which also checks 1.0.1 to 1.4.13 again and holds every language to the number of items of en.txt
        po = os.path.join(ROOT, 'contrib', 'platurum', 'locale', 'po')
        langs = sorted(n[:-3] for n in os.listdir(po) if n.endswith('.po'))
        d = os.path.join(ROOT, 'contrib', 'platurum', 'release-notes', '1.4.14')
        self.assertEqual(sorted(os.listdir(d)), sorted(['en.txt'] + [lang + '.txt' for lang in langs]))
        r = subprocess.run([sys.executable, '-I', CHECK_PY, '--release', '1.4.14'], capture_output=True, text=True,
                           timeout=60)
        self.assertEqual((r.returncode, r.stdout), (0, 'release notes: release 1.4.14: ok\n'))

    def test_the_notes_of_1_4_15(self):
        # BR-868: the notes of 1.4.15 are complete (en.txt + one file per po language) and pass the release check of
        # 1.4.15, which also checks 1.0.1 to 1.4.14 again and holds every language to the number of items of en.txt
        po = os.path.join(ROOT, 'contrib', 'platurum', 'locale', 'po')
        langs = sorted(n[:-3] for n in os.listdir(po) if n.endswith('.po'))
        d = os.path.join(ROOT, 'contrib', 'platurum', 'release-notes', '1.4.15')
        self.assertEqual(sorted(os.listdir(d)), sorted(['en.txt'] + [lang + '.txt' for lang in langs]))
        r = subprocess.run([sys.executable, '-I', CHECK_PY, '--release', '1.4.15'], capture_output=True, text=True,
                           timeout=60)
        self.assertEqual((r.returncode, r.stdout), (0, 'release notes: release 1.4.15: ok\n'))

    def test_the_notes_of_1_4_16(self):
        # BR-881: the notes of 1.4.16 are complete (en.txt + one file per po language) and pass the release check of
        # 1.4.16, which also checks 1.0.1 to 1.4.15 again and holds every language to the number of items of en.txt
        po = os.path.join(ROOT, 'contrib', 'platurum', 'locale', 'po')
        langs = sorted(n[:-3] for n in os.listdir(po) if n.endswith('.po'))
        d = os.path.join(ROOT, 'contrib', 'platurum', 'release-notes', '1.4.16')
        self.assertEqual(sorted(os.listdir(d)), sorted(['en.txt'] + [lang + '.txt' for lang in langs]))
        r = subprocess.run([sys.executable, '-I', CHECK_PY, '--release', '1.4.16'], capture_output=True, text=True,
                           timeout=60)
        self.assertEqual((r.returncode, r.stdout), (0, 'release notes: release 1.4.16: ok\n'))


class TestTheTreesVersion(_NewsBase):
    """behaviour (BR-378, BR-414, BR-494, notes-110, BR-551, BR-575, BR-587, BR-604, BR-609, BR-628, BR-634, BR-661,
    BR-674, BR-678, BR-686, BR-693, BR-706, BR-719, BR-730, BR-741, BR-761, BR-774, BR-788, BR-815, BR-849, BR-868,
    BR-881): the real QENews with nothing passed in — the app's version from electrum/version.py and the notes of the
    source tree (contrib/platurum/release-notes; the APK's copy is absent here) — takes 1.4.16 as current and shows its
    notes"""

    # the lines of 1.4.16, written here by hand: en and ru are the coordinator's texts of BR-881
    # (notes/tracks/release-1416, en-draft.txt and ru-draft.txt; ru has two U+00A0, written \xa0 here)
    EN_1_4_16 = [
        'If you open the same invoice again right after paying it on-chain, the wallet no longer asks you to pay it a '
        'second time.',
        'Two quick taps in the swap window no longer start two swaps.',
        'If you pay a Lightning invoice on-chain, the invoice\'s description now appears in the history right away.',
    ]
    RU_1_4_16 = [
        'Если снова открыть тот же счёт сразу после его ончейн-оплаты, кошелёк больше не предлагает оплатить его '
        'второй раз.',
        'Два быстрых нажатия в\xa0окне обмена больше не запускают два обмена.',
        'Если оплатить счёт Lightning ончейн, его описание теперь сразу видно в\xa0истории.',
    ]

    # the lines of 1.4.15, written here by hand: en and ru are the coordinator's texts of BR-868
    # (notes/tracks/release-1415, en-draft.txt and ru-draft.txt; ru has two U+00A0, written \xa0 here)
    EN_1_4_15 = [
        'If a channel closes while nearly all of its money is in unfinished payments, the wallet now gets your part '
        'back.',
        'If the network does not accept the transaction of a swap to Lightning, the wallet now sends it again while '
        'the swap window is open, and no longer says that the swap succeeded.',
    ]
    RU_1_4_15 = [
        'Если канал закрылся, когда почти все его деньги были в\xa0незавершённых платежах, кошелёк теперь возвращает '
        'вам вашу часть.',
        'Если сеть не приняла транзакцию обмена на Lightning, кошелёк теперь отправляет её снова, пока открыто окно '
        'обмена, и\xa0больше не говорит, что обмен удался.',
    ]

    # the lines of 1.4.14, written here by hand: en and ru are the coordinator's texts of BR-849
    # (notes/tracks/release-1414, en-draft.txt and ru-draft.txt; ru has one U+00A0, written \xa0 here)
    EN_1_4_14 = [
        'If you open another payment link while you are entering an amount or paying, the recipients and amounts of '
        'the two payments no longer get mixed up.',
        'After opening a payment link that the app cannot use, you can still pay the invoice that was already open.',
    ]
    RU_1_4_14 = [
        'Если вы откроете другую ссылку на оплату, пока вводите сумму или платите, получатели '
        'и\xa0суммы двух платежей больше не перепутаются.',
        'После перехода по ссылке на оплату, которую приложение не может использовать, уже открытый счёт по-прежнему '
        'можно оплатить.',
    ]

    # the lines of 1.4.13, written here by hand: en and ru are the coordinator's texts of BR-815
    # (notes/tracks/release-1413, en-draft.txt and ru-draft.txt; U+00A0 where they have it)
    EN_1_4_13 = [
        'During a long payment, the channel backup is no longer saved again at every attempt.',
        'If one large part of a split payment keeps being refused, the app now divides it into smaller ones '
        'sooner.',
        'The app warns you before deleting a wallet if a channel backup in it may still protect money.',
        'If a payment, a link or a channel backup fails, the app says more precisely why.',
    ]
    RU_1_4_13 = [
        'Во время долгой оплаты резервная копия каналов больше не сохраняется заново при каждой попытке.',
        'Если одну крупную часть разделённого платежа раз за разом не пропускают, приложение теперь делит её '
        'на меньшие части раньше, чем прежде.',
        'Перед удалением кошелька приложение предупредит, если от резервной копии канала в\u00a0нём ещё могут '
        'зависеть деньги.',
        'Если платёж не прошёл, ссылка не сработала или копия каналов не записалась, приложение точнее называет '
        'причину.',
    ]

    # the lines of 1.4.12, written here by hand: en and ru are the coordinator's texts of BR-788
    # (notes/tracks/release-1412, en-draft.txt and ru-draft.txt; U+00A0 where they have it)
    EN_1_4_12 = [
        'A payment no longer fails just because the recipient returned one of its parts or the connection was lost '
        'for a while.',
        'If you leave the app while it asks for your fingerprint, it asks again when you return, not for the '
        'password.',
        'One closed channel no longer stops the backup of the others.',
        'A closed channel with less left in it than the lowest fee can now be removed from the list.',
    ]
    RU_1_4_12 = [
        'Платёж больше не обрывается, если получатель вернул одну из его частей или на время пропала связь.',
        'Если уйти из приложения, пока оно ждёт отпечаток, после возвращения оно снова попросит отпечаток, '
        'а\u00a0не пароль.',
        'Один закрытый канал больше не мешает сохранять резервную копию остальных.',
        'Закрытый канал, где остаток меньше самой низкой комиссии, теперь можно убрать из списка.',
    ]

    # the lines of 1.4.11, written here by hand: en and ru are the coordinator's texts of BR-774
    # (notes/tracks/release-1411, en-draft.txt and ru-draft.txt; U+00A0 where they have it)
    EN_1_4_11 = [
        'If you shared a log or a channel backup and saved it over the same file in Downloads, the file was '
        'lost; now it stays intact.',
        'Money from a channel closed by another copy of your wallet while payments were in progress could be '
        'missing from this copy; the app now finds and returns it.',
        'The backup of such a channel no longer disappears before that money is back.',
    ]
    RU_1_4_11 = [
        'Если вы делились журналом или копией каналов и\u00a0сохраняли файл поверх того же самого в\u00a0папке '
        '«Загрузки», он пропадал; теперь файл остаётся цел.',
        'Если другая копия вашего кошелька закрыла канал, пока в\u00a0нём шли платежи, деньги из него могли не вернуться '
        'в\u00a0эту копию; теперь приложение находит и\u00a0возвращает их.',
        'Резервная копия такого канала больше не исчезает раньше, чем эти деньги вернутся.',
    ]

    # the lines of 1.4.10, written here by hand: en and ru are the coordinator's texts of BR-761
    # (notes/tracks/release-1410, en-draft.txt and ru-draft.txt; U+00A0 where they have it)
    EN_1_4_10 = [
        'Money from a channel closed by the other node could be missing from your wallet if the wallet file had '
        'been restored from an older copy; the app now finds and returns it, also from channels closed earlier.',
        'If a place of the channel backup did not answer for a while, the app now returns to it by itself, without '
        'a restart.',
    ]
    RU_1_4_10 = [
        'Деньги из канала, который закрыл другой узел, могли не вернуться в\u00a0кошелёк, если его файл '
        'восстановили из старой копии; теперь приложение находит и\u00a0возвращает их, в\u00a0том числе из '
        'каналов, закрытых раньше.',
        'Если место копии каналов какое-то время не\u00a0отвечало, приложение теперь само возвращается '
        'к\u00a0нему, без перезапуска.',
    ]

    # the lines of 1.4.9, written here by hand: en and ru are the coordinator's texts of BR-741
    # (notes/tracks/release-149, en-draft.txt and ru-draft.txt; U+00A0 where they have it)
    EN_1_4_9 = [
        'When you share the log, the button now shows that the file is being made and cannot be pressed again '
        'until it is ready; you can cancel.',
    ]
    RU_1_4_9 = [
        'Когда вы делитесь журналом, кнопка теперь показывает, что файл собирается, и, пока он не\u00a0готов, '
        'второй раз не\u00a0нажимается; сбор файла можно отменить.',
    ]

    # the lines of 1.4.8, written here by hand: en and ru are the coordinator's texts of BR-730
    # (notes/tracks/release-148, en-draft.txt and ru-draft.txt; U+00A0 where they have it)
    EN_1_4_8 = [
        'When cheap channels keep refusing a Lightning payment, the app now starts trying dearer ones sooner, '
        'within your fee limit.',
        'The cloud backup of your channels could stop until the next start if the app was opened without a connection; '
        'this is fixed.',
        'When the Channels tab has a red dot, the item that caused it now has one too.',
        'Pop-up messages no longer cover the buttons at the bottom of a page.',
    ]
    RU_1_4_8 = [
        'Если дешёвые каналы раз за разом не пропускают платёж Lightning, приложение теперь раньше '
        'начинает пробовать каналы подороже, в\u00a0пределах вашего лимита комиссии.',
        'Копия каналов в\u00a0облаке могла не обновляться до следующего запуска, если приложение открыли без связи; '
        'это исправлено.',
        'Если на вкладке «Каналы» горит красная точка, теперь такая\u00a0же стоит и\u00a0у\u00a0того пункта, '
        'который её зажёг.',
        'Всплывающие сообщения больше не закрывают кнопки внизу страницы.',
    ]

    # the lines of 1.4.7, written here by hand: en and ru are the coordinator's texts of BR-719
    # (notes/tracks/release-147, en-draft.txt and ru-draft.txt; U+00A0 where they have it)
    EN_1_4_7 = [
        'The app now misses fewer of the discounts some nodes give on a Lightning payment, '
        'so more payments fit your fee limit.',
        "When you pay a BOLT12 offer, its texts and your message to the recipient no longer go into the app's log.",
        'After a settings reset, the background check of your channels might not run until the next start; '
        'this is fixed.',
    ]
    RU_1_4_7 = [
        'Приложение теперь реже упускает скидки, которые некоторые узлы дают на платежи через Lightning, '
        'поэтому в\u00a0ваш лимит комиссии укладывается больше платежей.',
        'Когда вы платите по офферу BOLT12, его тексты и\u00a0ваше сообщение получателю больше не попадают '
        'в\u00a0журнал приложения.',
        'После сброса настроек фоновая проверка ваших каналов могла не работать до следующего запуска; '
        'это исправлено.',
    ]

    # the lines of 1.4.6, written here by hand: en and ru are the coordinator's texts of BR-706
    # (notes/tracks/release-146, en-draft.txt and ru-draft.txt; U+00A0 after the one-letter words, as there)
    EN_1_4_6 = [
        'When you pay over Lightning, the app now counts the extra fee some nodes on the way charge; '
        'before, they refused the payment.',
        "The label of a new Lightning payment you make holds only your own words; the recipient's description "
        'is shown separately.',
        'A damaged settings file no longer keeps the app from opening: it starts with default settings, '
        'your wallets in place.',
    ]
    RU_1_4_6 = [
        'Когда вы платите через Lightning, приложение теперь учитывает дополнительную комиссию, которую берут '
        'некоторые узлы по пути; раньше такие узлы отклоняли платёж.',
        'В\u00a0метке новых платежей, которые вы отправляете через Lightning, только ваши слова, '
        'а\u00a0описание получателя показано отдельно.',
        'Повреждённый файл настроек больше не мешает приложению открыться: оно запускается '
        'с\u00a0настройками по умолчанию, кошельки остаются на месте.',
    ]

    # the lines of 1.4.5, written here by hand: en and ru are the coordinator's texts of BR-693
    # (notes/tracks/release-145, en-draft.txt and ru-draft.txt)
    EN_1_4_5 = [
        'When you pay a Lightning address or an offer, the amount, or why you cannot pay yet, '
        'now shows above the pay button.',
        'If the phone closes the app while it saves a wallet, a temporary copy no longer shows up as a second wallet.',
        'After an interrupted password change, biometric confirmation no longer fails silently: '
        'the app asks for the wallet password.',
    ]
    RU_1_4_5 = [
        'Когда вы платите на Lightning-адрес или по офферу, над кнопкой оплаты теперь видна сумма платежа '
        'или причина, по которой платить пока нельзя.',
        'Если телефон закроет приложение во время сохранения кошелька, временный файл больше не появится '
        'в\u00a0списке как второй кошелёк.',
        'После прерванной смены пароля подтверждение биометрией больше не отменяется молча: '
        'приложение спрашивает пароль кошелька.',
    ]

    # the lines of 1.4.4, written here by hand: en and ru are the coordinator's texts of BR-686
    # (notes/tracks/release-144, en-draft.txt and ru-draft.txt; U+00A0 after the one-letter words, as there)
    EN_1_4_4 = [
        'Paying a Lightning address or an LNURL link now stays on one page, from the amount to the result.',
        'If a payment to an offer fails just as you leave the payment page, the app now tells you.',
        'If the biometric prompt cannot open, the app now asks for the wallet password instead of not responding.',
    ]
    RU_1_4_4 = [
        'Оплата на Lightning-адрес или по ссылке LNURL теперь проходит на одной странице: от суммы до результата.',
        'Если платёж по офферу сорвался как раз тогда, когда вы уходили со страницы оплаты, '
        'приложение теперь сообщает вам об этом.',
        'Если окно биометрии не открылось, приложение теперь спрашивает пароль кошелька, '
        'а\u00a0раньше никак не реагировало.',
    ]

    # the lines of 1.4.3, written here by hand: en and ru are the coordinator's texts of BR-678
    # (notes/tracks/release-143, en-draft.txt and ru-draft.txt; U+00A0 after the one-letter words, as there)
    EN_1_4_3 = [
        "An on-chain payment's label typed on the amount screen is now kept when you save the invoice.",
        'A saved invoice opened from the list shows its label again, and paying it keeps the label.',
        'Security updates of the network libraries the app uses for its connections.',
    ]
    RU_1_4_3 = [
        'Метка ончейн-платежа, набранная на экране суммы, теперь не теряется, если счёт сохранить.',
        'Сохранённый счёт, открытый из списка, снова показывает свою метку, и\u00a0при оплате она остаётся.',
        'Обновления безопасности библиотек, через которые приложение подключается к\u00a0сети.',
    ]

    # the lines of 1.4.2, written here by hand: en and ru are the coordinator's texts of BR-674
    # (notes/tracks/release-142, en-draft-v2.txt and ru-draft-v2.txt of round 1; U+00A0 after the one-letter word, as
    # there)
    EN_1_4_2 = [
        'Security updates: OpenSSL 3.5 and Python 3.14.',
        'An on-chain payment now shows it was sent in the window where you confirm it.',
        "An on-chain payment's label can now be typed on the amount screen.",
        'Cancelling a payment labels its replacement with the invoice description.',
        'A paid BOLT12 offer shows success in green; notices no longer hide buttons.',
        'Texts left in English are now translated.',
    ]
    RU_1_4_2 = [
        'Обновления безопасности: OpenSSL 3.5 и\u00a0Python 3.14.',
        'Отправку ончейн-платежа теперь показывает то же окно, в\u00a0котором его подтвердили.',
        'Метку ончейн-платежа теперь можно ввести на экране суммы.',
        'При отмене платежа описание счёта становится меткой заменившей его транзакции.',
        'Успешная оплата оффера BOLT12 отмечается зелёным; уведомления больше не перекрывают кнопки.',
        'Тексты, оставшиеся на английском, теперь переведены.',
    ]
    # the lines of 1.4.1, written here by hand: en and ru are the coordinator's texts of BR-661 (notes/tracks/release-141,
    # en-draft.txt and ru-draft.txt; U+00A0 after the one-letter words, as there)
    EN_1_4_1 = [
        'A transaction label is saved at once and is no longer lost when the app is closed or updated.',
        'Speeding up or cancelling a payment keeps its label on the transaction that replaces it.',
        'The payment confirmation window lets you type a label before sending.',
        'On a transaction page, a typed label is saved by Enter and when you leave the page.',
    ]
    RU_1_4_1 = [
        'Метка транзакции сохраняется сразу и\u00a0больше не теряется, когда приложение закрывают '
        'или обновляют.',
        'При ускорении или отмене платежа его метка переходит на заменившую его транзакцию.',
        'В\u00a0окне подтверждения платежа можно ввести метку ещё до отправки.',
        'На странице транзакции набранная метка сохраняется по Enter и\u00a0при уходе со страницы.',
    ]
    # the lines of 1.4.0, written here by hand: en and ru are the coordinator's texts of BR-634 (notes/tracks/notes-140,
    # en-draft.txt and ru-draft.txt; U+00A0 after the one-letter words and between 0 and sat, as there)
    EN_1_4_0 = [
        'You can now pay BOLT12 offers: paste or scan one, or open a payment link.',
        'The offer page shows the issuer, the expiry and the amount, or a field to enter it.',
        "Before connecting directly to an offer's issuer, the wallet asks you.",
        'LNURL-pay no longer asks the service for 0 sat while no amount is entered.',
        'Security and reliability fixes for the wallet and Lightning.',
    ]
    RU_1_4_0 = [
        'Теперь можно оплачивать офферы BOLT12: вставить или отсканировать оффер либо открыть платёжную ссылку.',
        'Страница оффера показывает, кем он выставлен, срок действия и\u00a0сумму или поле для её ввода.',
        'Кошелёк спрашивает разрешения, прежде чем подключиться напрямую к\u00a0тому, кем выставлен оффер.',
        'LNURL-pay: пока сумма не введена, сервису больше не уходит запрос на 0\u00a0sat.',
        'Исправления безопасности и\u00a0надёжности в\u00a0кошельке и\u00a0Lightning.',
    ]
    # the lines of 1.3.1 (BR-628), written here by hand from the coordinator's approved files of BR-628 (en and ru;
    # U+00A0 after the one-letter words and before "же", as there)
    EN_1_3_1 = [
        'A sat field now accepts bitcoin: a typed or pasted fraction is read as bitcoin, not as a few sats.',
        'A badge next to the digits shows the amount in sats; exactly that amount is paid or requested.',
        'A tap on the badge, moving to the next field or the Enter key turns the amount into sats.',
        'In the Lightning address payment window, the sat and fiat fields are now the same width.',
    ]
    RU_1_3_1 = [
        'В\u00a0поле суммы в\u00a0sat теперь можно вводить биткоины: набранное или вставленное дробное число '
        'считается биткоинами, а\u00a0не несколькими сатоши.',
        'Рядом с\u00a0цифрами появляется плашка с\u00a0суммой в\u00a0sat; '
        'оплачивается или запрашивается именно эта сумма.',
        'Нажатие на плашку, переход к\u00a0следующему полю или нажатие клавиши ввода ставят в\u00a0поле ту\u00a0же '
        'сумму в\u00a0sat.',
        'В\u00a0окне оплаты на адрес Lightning поля sat и\u00a0местной валюты теперь одной ширины.',
    ]
    # the lines of 1.3.0 (BR-609), written here by hand: en is the text of the board item BR-609, ru the coordinator's
    # approved file (U+00A0 after the one-letter words, as there)
    EN_1_3_0 = [
        'LNURL-auth: wallets restored from BIP39 seed words now log in to sites, with or without a passphrase.',
        'For a BIP39 wallet restored earlier, you only need to enable login once: '
        'the login window asks for its seed words.',
        'The seed words and the passphrase are not kept; the wallet keeps only a key for logging in to sites.',
    ]
    RU_1_3_0 = [
        'LNURL-auth: кошелёк, восстановленный из сид-фразы BIP39, теперь может входить на сайты — '
        'с\u00a0кодовой фразой и\u00a0без неё.',
        'В\u00a0кошельке BIP39, восстановленном раньше, вход нужно включить лишь один раз: окно входа попросит '
        'сид-фразу кошелька.',
        'Сид-фраза и\u00a0кодовая фраза не сохраняются: кошелёк хранит только ключ для входа на сайты.',
    ]
    # the lines of 1.2.1 (BR-604), written here by hand the same way
    EN_1_2_1 = [
        'LNURL-withdraw: the window shows it is waiting for the site, and every withdrawal ends with a result.',
        'LNURL-auth: login links that contain spaces or non-Latin letters now work.',
        'When an on-chain payment arrives, the page that opens offers to close it first, with fee bumping below.',
        'A tap on a button gives a short vibration if touch vibration is on in the system.',
    ]
    RU_1_2_1 = [
        'LNURL-withdraw: окно показывает, что ждёт платёж от сайта, и\u00a0каждый вывод доводится до итога.',
        'LNURL-auth: ссылки для входа с\u00a0пробелами или нелатинскими буквами теперь работают.',
        'Когда приходит ончейн-платёж, на открывшейся странице первой стоит кнопка закрытия, '
        'а\u00a0кнопка повышения комиссии — ниже.',
        'Кнопки отвечают на нажатие короткой вибрацией, если в\u00a0системе включена вибрация при касании.',
    ]

    def tree_news(self, cfg, lang):
        from electrum.gui.qml.qenews import QENews
        return QENews(cfg, debug_build=False, language=lang)

    def test_an_update_from_1_4_15_seen(self):
        # BR-881 acceptance: after 1.4.15 the sheet shows the three lines of 1.4.16 alone, and 1.4.15 sits below them
        # behind "Earlier versions", with its two lines
        cfg = self.config(platurum_terms_of_use_accepted=1, platurum_news_installed_from='1.0.0',
                          platurum_news_seen={'whatsnew': '1.4.15'}, platurum_whatsnew_from='1.4.14')
        en = self.tree_news(cfg, 'en_UK')
        self.assertEqual(en.lit, NODES)
        self.assertEqual(en.notes(), [{'version': '1.4.16', 'items': self.EN_1_4_16}])
        self.assertEqual(en.earlier('1.4.16', 1), [{'version': '1.4.15', 'items': self.EN_1_4_15}])
        ru = self.tree_news(cfg, 'ru_RU')
        self.assertEqual(ru.notes(), [{'version': '1.4.16', 'items': self.RU_1_4_16}])
        self.assertEqual(ru.earlier('1.4.16', 1), [{'version': '1.4.15', 'items': self.RU_1_4_15}])
        for news in (en, ru):
            self.assertTrue(news.hasEarlier('1.4.16'))
        en.markSeen('whatsnew')
        self.assertEqual(self.stored(), ('1.0.0', {'whatsnew': '1.4.16'}, '1.4.15'))
        self.assertEqual(en.lit, [])
        # the sheet opened once more shows the same
        self.assertEqual(en.notes(), [{'version': '1.4.16', 'items': self.EN_1_4_16}])

    def test_an_update_from_1_4_14_seen(self):
        # 1.4.15 skipped (BR-881 acceptance): the sheet shows the three lines of 1.4.16 above the two lines of 1.4.15
        # (BR-868), newest first (design 4.6), and 1.4.14 sits below them behind "Earlier versions", with its two lines
        cfg = self.config(platurum_terms_of_use_accepted=1, platurum_news_installed_from='1.0.0',
                          platurum_news_seen={'whatsnew': '1.4.14'}, platurum_whatsnew_from='1.4.13')
        en = self.tree_news(cfg, 'en_UK')
        self.assertEqual(en.lit, NODES)
        self.assertEqual(en.notes(), [{'version': '1.4.16', 'items': self.EN_1_4_16},
                                      {'version': '1.4.15', 'items': self.EN_1_4_15}])
        self.assertEqual(en.earlier('1.4.15', 1), [{'version': '1.4.14', 'items': self.EN_1_4_14}])
        ru = self.tree_news(cfg, 'ru_RU')
        self.assertEqual(ru.notes(), [{'version': '1.4.16', 'items': self.RU_1_4_16},
                                      {'version': '1.4.15', 'items': self.RU_1_4_15}])
        self.assertEqual(ru.earlier('1.4.15', 1), [{'version': '1.4.14', 'items': self.RU_1_4_14}])
        for news in (en, ru):
            self.assertTrue(news.hasEarlier('1.4.15'))
        en.markSeen('whatsnew')
        self.assertEqual(self.stored(), ('1.0.0', {'whatsnew': '1.4.16'}, '1.4.14'))
        self.assertEqual(en.lit, [])
        # the sheet opened once more shows the same
        self.assertEqual(en.notes(), [{'version': '1.4.16', 'items': self.EN_1_4_16},
                                      {'version': '1.4.15', 'items': self.EN_1_4_15}])

    def test_an_update_from_1_4_13_seen(self):
        # 1.4.14 and 1.4.15 skipped: the sheet shows the three lines of 1.4.16 (BR-881) above the two lines of 1.4.15
        # (BR-868) and the two lines of 1.4.14 (BR-849), newest first (design 4.6), and 1.4.13 sits below them behind
        # "Earlier versions", with its four lines
        cfg = self.config(platurum_terms_of_use_accepted=1, platurum_news_installed_from='1.0.0',
                          platurum_news_seen={'whatsnew': '1.4.13'}, platurum_whatsnew_from='1.4.12')
        en = self.tree_news(cfg, 'en_UK')
        self.assertEqual(en.lit, NODES)
        self.assertEqual(en.notes(), [{'version': '1.4.16', 'items': self.EN_1_4_16},
                                      {'version': '1.4.15', 'items': self.EN_1_4_15},
                                      {'version': '1.4.14', 'items': self.EN_1_4_14}])
        self.assertEqual(en.earlier('1.4.14', 1), [{'version': '1.4.13', 'items': self.EN_1_4_13}])
        ru = self.tree_news(cfg, 'ru_RU')
        self.assertEqual(ru.notes(), [{'version': '1.4.16', 'items': self.RU_1_4_16},
                                      {'version': '1.4.15', 'items': self.RU_1_4_15},
                                      {'version': '1.4.14', 'items': self.RU_1_4_14}])
        self.assertEqual(ru.earlier('1.4.14', 1), [{'version': '1.4.13', 'items': self.RU_1_4_13}])
        for news in (en, ru):
            self.assertTrue(news.hasEarlier('1.4.14'))
        en.markSeen('whatsnew')
        self.assertEqual(self.stored(), ('1.0.0', {'whatsnew': '1.4.16'}, '1.4.13'))
        self.assertEqual(en.lit, [])
        # the sheet opened once more shows the same
        self.assertEqual(en.notes(), [{'version': '1.4.16', 'items': self.EN_1_4_16},
                                      {'version': '1.4.15', 'items': self.EN_1_4_15},
                                      {'version': '1.4.14', 'items': self.EN_1_4_14}])

    def test_an_update_from_1_4_12_seen(self):
        # 1.4.13 to 1.4.15 skipped: the sheet shows the three lines of 1.4.16 (BR-881) above the two lines of 1.4.15
        # (BR-868), the two lines of 1.4.14 (BR-849) and the four lines of 1.4.13 (BR-815), newest first (design 4.6),
        # and 1.4.12 sits below them behind "Earlier versions", with its four lines
        cfg = self.config(platurum_terms_of_use_accepted=1, platurum_news_installed_from='1.0.0',
                          platurum_news_seen={'whatsnew': '1.4.12'}, platurum_whatsnew_from='1.4.11')
        en = self.tree_news(cfg, 'en_UK')
        self.assertEqual(en.lit, NODES)
        self.assertEqual(en.notes(), [{'version': '1.4.16', 'items': self.EN_1_4_16},
                                      {'version': '1.4.15', 'items': self.EN_1_4_15},
                                      {'version': '1.4.14', 'items': self.EN_1_4_14},
                                      {'version': '1.4.13', 'items': self.EN_1_4_13}])
        self.assertEqual(en.earlier('1.4.13', 1), [{'version': '1.4.12', 'items': self.EN_1_4_12}])
        ru = self.tree_news(cfg, 'ru_RU')
        self.assertEqual(ru.notes(), [{'version': '1.4.16', 'items': self.RU_1_4_16},
                                      {'version': '1.4.15', 'items': self.RU_1_4_15},
                                      {'version': '1.4.14', 'items': self.RU_1_4_14},
                                      {'version': '1.4.13', 'items': self.RU_1_4_13}])
        self.assertEqual(ru.earlier('1.4.13', 1), [{'version': '1.4.12', 'items': self.RU_1_4_12}])
        for news in (en, ru):
            self.assertTrue(news.hasEarlier('1.4.13'))
        en.markSeen('whatsnew')
        self.assertEqual(self.stored(), ('1.0.0', {'whatsnew': '1.4.16'}, '1.4.12'))
        self.assertEqual(en.lit, [])
        # the sheet opened once more shows the same
        self.assertEqual(en.notes(), [{'version': '1.4.16', 'items': self.EN_1_4_16},
                                      {'version': '1.4.15', 'items': self.EN_1_4_15},
                                      {'version': '1.4.14', 'items': self.EN_1_4_14},
                                      {'version': '1.4.13', 'items': self.EN_1_4_13}])

    def test_an_update_from_1_4_11_seen(self):
        # 1.4.12 to 1.4.15 skipped: the sheet shows the three lines of 1.4.16 (BR-881) above the two lines of 1.4.15
        # (BR-868), the two lines of 1.4.14 (BR-849), the four lines of 1.4.13 (BR-815) and the four lines of 1.4.12
        # (BR-788), newest first (design 4.6), and 1.4.11 sits below them behind "Earlier versions", with its three
        # lines
        cfg = self.config(platurum_terms_of_use_accepted=1, platurum_news_installed_from='1.0.0',
                          platurum_news_seen={'whatsnew': '1.4.11'}, platurum_whatsnew_from='1.4.10')
        en = self.tree_news(cfg, 'en_UK')
        self.assertEqual(en.lit, NODES)
        self.assertEqual(en.notes(), [{'version': '1.4.16', 'items': self.EN_1_4_16},
                                      {'version': '1.4.15', 'items': self.EN_1_4_15},
                                      {'version': '1.4.14', 'items': self.EN_1_4_14},
                                      {'version': '1.4.13', 'items': self.EN_1_4_13},
                                      {'version': '1.4.12', 'items': self.EN_1_4_12}])
        self.assertEqual(en.earlier('1.4.12', 1), [{'version': '1.4.11', 'items': self.EN_1_4_11}])
        ru = self.tree_news(cfg, 'ru_RU')
        self.assertEqual(ru.notes(), [{'version': '1.4.16', 'items': self.RU_1_4_16},
                                      {'version': '1.4.15', 'items': self.RU_1_4_15},
                                      {'version': '1.4.14', 'items': self.RU_1_4_14},
                                      {'version': '1.4.13', 'items': self.RU_1_4_13},
                                      {'version': '1.4.12', 'items': self.RU_1_4_12}])
        self.assertEqual(ru.earlier('1.4.12', 1), [{'version': '1.4.11', 'items': self.RU_1_4_11}])
        for news in (en, ru):
            self.assertTrue(news.hasEarlier('1.4.12'))
        en.markSeen('whatsnew')
        self.assertEqual(self.stored(), ('1.0.0', {'whatsnew': '1.4.16'}, '1.4.11'))
        self.assertEqual(en.lit, [])
        # the sheet opened once more shows the same
        self.assertEqual(en.notes(), [{'version': '1.4.16', 'items': self.EN_1_4_16},
                                      {'version': '1.4.15', 'items': self.EN_1_4_15},
                                      {'version': '1.4.14', 'items': self.EN_1_4_14},
                                      {'version': '1.4.13', 'items': self.EN_1_4_13},
                                      {'version': '1.4.12', 'items': self.EN_1_4_12}])

    def test_an_update_from_1_4_10_seen(self):
        # 1.4.11 to 1.4.15 skipped: the sheet shows the three lines of 1.4.16 (BR-881) above the two lines of 1.4.15
        # (BR-868), the two lines of 1.4.14 (BR-849), the four lines of 1.4.13 (BR-815), the four lines of 1.4.12
        # (BR-788) and the three lines of 1.4.11 (BR-774), newest first (design 4.6), and 1.4.10 sits below them behind
        # "Earlier versions", with its two lines
        cfg = self.config(platurum_terms_of_use_accepted=1, platurum_news_installed_from='1.0.0',
                          platurum_news_seen={'whatsnew': '1.4.10'}, platurum_whatsnew_from='1.4.9')
        en = self.tree_news(cfg, 'en_UK')
        self.assertEqual(en.lit, NODES)
        self.assertEqual(en.notes(), [{'version': '1.4.16', 'items': self.EN_1_4_16},
                                      {'version': '1.4.15', 'items': self.EN_1_4_15},
                                      {'version': '1.4.14', 'items': self.EN_1_4_14},
                                      {'version': '1.4.13', 'items': self.EN_1_4_13},
                                      {'version': '1.4.12', 'items': self.EN_1_4_12},
                                      {'version': '1.4.11', 'items': self.EN_1_4_11}])
        self.assertEqual(en.earlier('1.4.11', 1), [{'version': '1.4.10', 'items': self.EN_1_4_10}])
        ru = self.tree_news(cfg, 'ru_RU')
        self.assertEqual(ru.notes(), [{'version': '1.4.16', 'items': self.RU_1_4_16},
                                      {'version': '1.4.15', 'items': self.RU_1_4_15},
                                      {'version': '1.4.14', 'items': self.RU_1_4_14},
                                      {'version': '1.4.13', 'items': self.RU_1_4_13},
                                      {'version': '1.4.12', 'items': self.RU_1_4_12},
                                      {'version': '1.4.11', 'items': self.RU_1_4_11}])
        self.assertEqual(ru.earlier('1.4.11', 1), [{'version': '1.4.10', 'items': self.RU_1_4_10}])
        for news in (en, ru):
            self.assertTrue(news.hasEarlier('1.4.11'))
        en.markSeen('whatsnew')
        self.assertEqual(self.stored(), ('1.0.0', {'whatsnew': '1.4.16'}, '1.4.10'))
        self.assertEqual(en.lit, [])
        # the sheet opened once more shows the same
        self.assertEqual(en.notes(), [{'version': '1.4.16', 'items': self.EN_1_4_16},
                                      {'version': '1.4.15', 'items': self.EN_1_4_15},
                                      {'version': '1.4.14', 'items': self.EN_1_4_14},
                                      {'version': '1.4.13', 'items': self.EN_1_4_13},
                                      {'version': '1.4.12', 'items': self.EN_1_4_12},
                                      {'version': '1.4.11', 'items': self.EN_1_4_11}])

    def test_an_update_from_1_4_9_seen(self):
        # 1.4.10 to 1.4.15 skipped: the sheet shows the lines of 1.4.16, 1.4.15, 1.4.14, 1.4.13, 1.4.12 and 1.4.11 above
        # the two lines of 1.4.10 (BR-761), newest first (design 4.6), and 1.4.9 sits below them behind "Earlier
        # versions", with its one line
        cfg = self.config(platurum_terms_of_use_accepted=1, platurum_news_installed_from='1.0.0',
                          platurum_news_seen={'whatsnew': '1.4.9'}, platurum_whatsnew_from='1.4.8')
        en = self.tree_news(cfg, 'en_UK')
        self.assertEqual(en.lit, NODES)
        self.assertEqual(en.notes(), [{'version': '1.4.16', 'items': self.EN_1_4_16},
                                      {'version': '1.4.15', 'items': self.EN_1_4_15},
                                      {'version': '1.4.14', 'items': self.EN_1_4_14},
                                      {'version': '1.4.13', 'items': self.EN_1_4_13},
                                      {'version': '1.4.12', 'items': self.EN_1_4_12},
                                      {'version': '1.4.11', 'items': self.EN_1_4_11},
                                      {'version': '1.4.10', 'items': self.EN_1_4_10}])
        self.assertEqual(en.earlier('1.4.10', 1), [{'version': '1.4.9', 'items': self.EN_1_4_9}])
        ru = self.tree_news(cfg, 'ru_RU')
        self.assertEqual(ru.notes(), [{'version': '1.4.16', 'items': self.RU_1_4_16},
                                      {'version': '1.4.15', 'items': self.RU_1_4_15},
                                      {'version': '1.4.14', 'items': self.RU_1_4_14},
                                      {'version': '1.4.13', 'items': self.RU_1_4_13},
                                      {'version': '1.4.12', 'items': self.RU_1_4_12},
                                      {'version': '1.4.11', 'items': self.RU_1_4_11},
                                      {'version': '1.4.10', 'items': self.RU_1_4_10}])
        self.assertEqual(ru.earlier('1.4.10', 1), [{'version': '1.4.9', 'items': self.RU_1_4_9}])
        for news in (en, ru):
            self.assertTrue(news.hasEarlier('1.4.10'))
        en.markSeen('whatsnew')
        self.assertEqual(self.stored(), ('1.0.0', {'whatsnew': '1.4.16'}, '1.4.9'))
        self.assertEqual(en.lit, [])

    def test_an_update_from_1_4_8_seen(self):
        # 1.4.9 to 1.4.15 skipped: the sheet shows the lines of 1.4.16, 1.4.15, 1.4.14, 1.4.13, 1.4.12, 1.4.11 and
        # 1.4.10 above the one line of 1.4.9 (BR-741), newest first (design 4.6), and 1.4.8 sits below them behind
        # "Earlier versions", with its four lines
        cfg = self.config(platurum_terms_of_use_accepted=1, platurum_news_installed_from='1.0.0',
                          platurum_news_seen={'whatsnew': '1.4.8'}, platurum_whatsnew_from='1.4.7')
        en = self.tree_news(cfg, 'en_UK')
        self.assertEqual(en.lit, NODES)
        self.assertEqual(en.notes(), [{'version': '1.4.16', 'items': self.EN_1_4_16},
                                      {'version': '1.4.15', 'items': self.EN_1_4_15},
                                      {'version': '1.4.14', 'items': self.EN_1_4_14},
                                      {'version': '1.4.13', 'items': self.EN_1_4_13},
                                      {'version': '1.4.12', 'items': self.EN_1_4_12},
                                      {'version': '1.4.11', 'items': self.EN_1_4_11},
                                      {'version': '1.4.10', 'items': self.EN_1_4_10},
                                      {'version': '1.4.9', 'items': self.EN_1_4_9}])
        self.assertEqual(en.earlier('1.4.9', 1), [{'version': '1.4.8', 'items': self.EN_1_4_8}])
        ru = self.tree_news(cfg, 'ru_RU')
        self.assertEqual(ru.notes(), [{'version': '1.4.16', 'items': self.RU_1_4_16},
                                      {'version': '1.4.15', 'items': self.RU_1_4_15},
                                      {'version': '1.4.14', 'items': self.RU_1_4_14},
                                      {'version': '1.4.13', 'items': self.RU_1_4_13},
                                      {'version': '1.4.12', 'items': self.RU_1_4_12},
                                      {'version': '1.4.11', 'items': self.RU_1_4_11},
                                      {'version': '1.4.10', 'items': self.RU_1_4_10},
                                      {'version': '1.4.9', 'items': self.RU_1_4_9}])
        self.assertEqual(ru.earlier('1.4.9', 1), [{'version': '1.4.8', 'items': self.RU_1_4_8}])
        for news in (en, ru):
            self.assertTrue(news.hasEarlier('1.4.9'))
        en.markSeen('whatsnew')
        self.assertEqual(self.stored(), ('1.0.0', {'whatsnew': '1.4.16'}, '1.4.8'))
        self.assertEqual(en.lit, [])
        # the sheet opened once more shows the same: 1.4.16 to 1.4.10 are newer than 1.4.9 there too (BR-761, review)
        self.assertEqual(en.notes(), [{'version': '1.4.16', 'items': self.EN_1_4_16},
                                      {'version': '1.4.15', 'items': self.EN_1_4_15},
                                      {'version': '1.4.14', 'items': self.EN_1_4_14},
                                      {'version': '1.4.13', 'items': self.EN_1_4_13},
                                      {'version': '1.4.12', 'items': self.EN_1_4_12},
                                      {'version': '1.4.11', 'items': self.EN_1_4_11},
                                      {'version': '1.4.10', 'items': self.EN_1_4_10},
                                      {'version': '1.4.9', 'items': self.EN_1_4_9}])

    def test_an_update_from_1_4_7_seen(self):
        # 1.4.8 to 1.4.15 skipped: the sheet shows the lines of 1.4.16, 1.4.15, 1.4.14, 1.4.13, 1.4.12, 1.4.11, 1.4.10
        # and 1.4.9 above the four lines of 1.4.8 (BR-730), newest first (design 4.6), and 1.4.7 sits below them behind
        # "Earlier versions"
        cfg = self.config(platurum_terms_of_use_accepted=1, platurum_news_installed_from='1.0.0',
                          platurum_news_seen={'whatsnew': '1.4.7'}, platurum_whatsnew_from='1.4.6')
        en = self.tree_news(cfg, 'en_UK')
        self.assertEqual(en.lit, NODES)
        self.assertEqual(en.notes(), [{'version': '1.4.16', 'items': self.EN_1_4_16},
                                      {'version': '1.4.15', 'items': self.EN_1_4_15},
                                      {'version': '1.4.14', 'items': self.EN_1_4_14},
                                      {'version': '1.4.13', 'items': self.EN_1_4_13},
                                      {'version': '1.4.12', 'items': self.EN_1_4_12},
                                      {'version': '1.4.11', 'items': self.EN_1_4_11},
                                      {'version': '1.4.10', 'items': self.EN_1_4_10},
                                      {'version': '1.4.9', 'items': self.EN_1_4_9},
                                      {'version': '1.4.8', 'items': self.EN_1_4_8}])
        ru = self.tree_news(cfg, 'ru_RU')
        self.assertEqual(ru.notes(), [{'version': '1.4.16', 'items': self.RU_1_4_16},
                                      {'version': '1.4.15', 'items': self.RU_1_4_15},
                                      {'version': '1.4.14', 'items': self.RU_1_4_14},
                                      {'version': '1.4.13', 'items': self.RU_1_4_13},
                                      {'version': '1.4.12', 'items': self.RU_1_4_12},
                                      {'version': '1.4.11', 'items': self.RU_1_4_11},
                                      {'version': '1.4.10', 'items': self.RU_1_4_10},
                                      {'version': '1.4.9', 'items': self.RU_1_4_9},
                                      {'version': '1.4.8', 'items': self.RU_1_4_8}])
        for news in (en, ru):
            self.assertTrue(news.hasEarlier('1.4.8'))
            self.assertEqual([n['version'] for n in news.earlier('1.4.8', 1)], ['1.4.7'])
        en.markSeen('whatsnew')
        self.assertEqual(self.stored(), ('1.0.0', {'whatsnew': '1.4.16'}, '1.4.7'))
        self.assertEqual(en.lit, [])

    def test_an_update_from_1_4_6_seen(self):
        # 1.4.7 to 1.4.15 skipped: the sheet shows the lines of 1.4.16, 1.4.15, 1.4.14, 1.4.13, 1.4.12, 1.4.11, 1.4.10,
        # 1.4.9 and 1.4.8 above the three lines of 1.4.7 (BR-719), newest first (design 4.6), and 1.4.6 sits below them
        # behind "Earlier versions"
        cfg = self.config(platurum_terms_of_use_accepted=1, platurum_news_installed_from='1.0.0',
                          platurum_news_seen={'whatsnew': '1.4.6'}, platurum_whatsnew_from='1.4.5')
        en = self.tree_news(cfg, 'en_UK')
        self.assertEqual(en.lit, NODES)
        self.assertEqual(en.notes(), [{'version': '1.4.16', 'items': self.EN_1_4_16},
                                      {'version': '1.4.15', 'items': self.EN_1_4_15},
                                      {'version': '1.4.14', 'items': self.EN_1_4_14},
                                      {'version': '1.4.13', 'items': self.EN_1_4_13},
                                      {'version': '1.4.12', 'items': self.EN_1_4_12},
                                      {'version': '1.4.11', 'items': self.EN_1_4_11},
                                      {'version': '1.4.10', 'items': self.EN_1_4_10},
                                      {'version': '1.4.9', 'items': self.EN_1_4_9},
                                      {'version': '1.4.8', 'items': self.EN_1_4_8},
                                      {'version': '1.4.7', 'items': self.EN_1_4_7}])
        ru = self.tree_news(cfg, 'ru_RU')
        self.assertEqual(ru.notes(), [{'version': '1.4.16', 'items': self.RU_1_4_16},
                                      {'version': '1.4.15', 'items': self.RU_1_4_15},
                                      {'version': '1.4.14', 'items': self.RU_1_4_14},
                                      {'version': '1.4.13', 'items': self.RU_1_4_13},
                                      {'version': '1.4.12', 'items': self.RU_1_4_12},
                                      {'version': '1.4.11', 'items': self.RU_1_4_11},
                                      {'version': '1.4.10', 'items': self.RU_1_4_10},
                                      {'version': '1.4.9', 'items': self.RU_1_4_9},
                                      {'version': '1.4.8', 'items': self.RU_1_4_8},
                                      {'version': '1.4.7', 'items': self.RU_1_4_7}])
        for news in (en, ru):
            self.assertTrue(news.hasEarlier('1.4.7'))
            self.assertEqual([n['version'] for n in news.earlier('1.4.7', 1)], ['1.4.6'])
        en.markSeen('whatsnew')
        self.assertEqual(self.stored(), ('1.0.0', {'whatsnew': '1.4.16'}, '1.4.6'))
        self.assertEqual(en.lit, [])

    def test_an_update_from_1_4_5_seen(self):
        # 1.4.6 to 1.4.15 skipped: the sheet shows the lines of 1.4.16, 1.4.15, 1.4.14, 1.4.13, 1.4.12, 1.4.11, 1.4.10,
        # 1.4.9, 1.4.8 and 1.4.7 above the three lines of 1.4.6 (BR-706), newest first (design 4.6), and 1.4.5 sits
        # below them behind "Earlier versions"
        cfg = self.config(platurum_terms_of_use_accepted=1, platurum_news_installed_from='1.0.0',
                          platurum_news_seen={'whatsnew': '1.4.5'}, platurum_whatsnew_from='1.4.4')
        en = self.tree_news(cfg, 'en_UK')
        self.assertEqual(en.lit, NODES)
        self.assertEqual(en.notes(), [{'version': '1.4.16', 'items': self.EN_1_4_16},
                                      {'version': '1.4.15', 'items': self.EN_1_4_15},
                                      {'version': '1.4.14', 'items': self.EN_1_4_14},
                                      {'version': '1.4.13', 'items': self.EN_1_4_13},
                                      {'version': '1.4.12', 'items': self.EN_1_4_12},
                                      {'version': '1.4.11', 'items': self.EN_1_4_11},
                                      {'version': '1.4.10', 'items': self.EN_1_4_10},
                                      {'version': '1.4.9', 'items': self.EN_1_4_9},
                                      {'version': '1.4.8', 'items': self.EN_1_4_8},
                                      {'version': '1.4.7', 'items': self.EN_1_4_7},
                                      {'version': '1.4.6', 'items': self.EN_1_4_6}])
        ru = self.tree_news(cfg, 'ru_RU')
        self.assertEqual(ru.notes(), [{'version': '1.4.16', 'items': self.RU_1_4_16},
                                      {'version': '1.4.15', 'items': self.RU_1_4_15},
                                      {'version': '1.4.14', 'items': self.RU_1_4_14},
                                      {'version': '1.4.13', 'items': self.RU_1_4_13},
                                      {'version': '1.4.12', 'items': self.RU_1_4_12},
                                      {'version': '1.4.11', 'items': self.RU_1_4_11},
                                      {'version': '1.4.10', 'items': self.RU_1_4_10},
                                      {'version': '1.4.9', 'items': self.RU_1_4_9},
                                      {'version': '1.4.8', 'items': self.RU_1_4_8},
                                      {'version': '1.4.7', 'items': self.RU_1_4_7},
                                      {'version': '1.4.6', 'items': self.RU_1_4_6}])
        for news in (en, ru):
            self.assertTrue(news.hasEarlier('1.4.6'))
            self.assertEqual([n['version'] for n in news.earlier('1.4.6', 1)], ['1.4.5'])
        en.markSeen('whatsnew')
        self.assertEqual(self.stored(), ('1.0.0', {'whatsnew': '1.4.16'}, '1.4.5'))
        self.assertEqual(en.lit, [])

    def test_an_update_from_1_4_4_seen(self):
        # 1.4.5 to 1.4.15 skipped: the sheet shows the lines of 1.4.16, 1.4.15, 1.4.14, 1.4.13, 1.4.12, 1.4.11, 1.4.10,
        # 1.4.9, 1.4.8, 1.4.7 and 1.4.6 above the three lines of 1.4.5 (BR-693), newest first (design 4.6), and 1.4.4
        # sits below them behind "Earlier versions"
        cfg = self.config(platurum_terms_of_use_accepted=1, platurum_news_installed_from='1.0.0',
                          platurum_news_seen={'whatsnew': '1.4.4'}, platurum_whatsnew_from='1.4.3')
        en = self.tree_news(cfg, 'en_UK')
        self.assertEqual(en.lit, NODES)
        self.assertEqual(en.notes(), [{'version': '1.4.16', 'items': self.EN_1_4_16},
                                      {'version': '1.4.15', 'items': self.EN_1_4_15},
                                      {'version': '1.4.14', 'items': self.EN_1_4_14},
                                      {'version': '1.4.13', 'items': self.EN_1_4_13},
                                      {'version': '1.4.12', 'items': self.EN_1_4_12},
                                      {'version': '1.4.11', 'items': self.EN_1_4_11},
                                      {'version': '1.4.10', 'items': self.EN_1_4_10},
                                      {'version': '1.4.9', 'items': self.EN_1_4_9},
                                      {'version': '1.4.8', 'items': self.EN_1_4_8},
                                      {'version': '1.4.7', 'items': self.EN_1_4_7},
                                      {'version': '1.4.6', 'items': self.EN_1_4_6},
                                      {'version': '1.4.5', 'items': self.EN_1_4_5}])
        ru = self.tree_news(cfg, 'ru_RU')
        self.assertEqual(ru.notes(), [{'version': '1.4.16', 'items': self.RU_1_4_16},
                                      {'version': '1.4.15', 'items': self.RU_1_4_15},
                                      {'version': '1.4.14', 'items': self.RU_1_4_14},
                                      {'version': '1.4.13', 'items': self.RU_1_4_13},
                                      {'version': '1.4.12', 'items': self.RU_1_4_12},
                                      {'version': '1.4.11', 'items': self.RU_1_4_11},
                                      {'version': '1.4.10', 'items': self.RU_1_4_10},
                                      {'version': '1.4.9', 'items': self.RU_1_4_9},
                                      {'version': '1.4.8', 'items': self.RU_1_4_8},
                                      {'version': '1.4.7', 'items': self.RU_1_4_7},
                                      {'version': '1.4.6', 'items': self.RU_1_4_6},
                                      {'version': '1.4.5', 'items': self.RU_1_4_5}])
        for news in (en, ru):
            self.assertTrue(news.hasEarlier('1.4.5'))
            self.assertEqual([n['version'] for n in news.earlier('1.4.5', 1)], ['1.4.4'])
        en.markSeen('whatsnew')
        self.assertEqual(self.stored(), ('1.0.0', {'whatsnew': '1.4.16'}, '1.4.4'))
        self.assertEqual(en.lit, [])

    def test_an_update_from_1_4_3_seen(self):
        # 1.4.4 to 1.4.15 skipped: the sheet shows the lines of 1.4.16, 1.4.15, 1.4.14, 1.4.13, 1.4.12, 1.4.11, 1.4.10,
        # 1.4.9, 1.4.8, 1.4.7, 1.4.6 and 1.4.5 above the three lines of 1.4.4 (BR-686), newest first (design 4.6), and
        # 1.4.3 sits below them behind "Earlier versions"
        cfg = self.config(platurum_terms_of_use_accepted=1, platurum_news_installed_from='1.0.0',
                          platurum_news_seen={'whatsnew': '1.4.3'}, platurum_whatsnew_from='1.4.2')
        en = self.tree_news(cfg, 'en_UK')
        self.assertEqual(en.lit, NODES)
        self.assertEqual(en.notes(), [{'version': '1.4.16', 'items': self.EN_1_4_16},
                                      {'version': '1.4.15', 'items': self.EN_1_4_15},
                                      {'version': '1.4.14', 'items': self.EN_1_4_14},
                                      {'version': '1.4.13', 'items': self.EN_1_4_13},
                                      {'version': '1.4.12', 'items': self.EN_1_4_12},
                                      {'version': '1.4.11', 'items': self.EN_1_4_11},
                                      {'version': '1.4.10', 'items': self.EN_1_4_10},
                                      {'version': '1.4.9', 'items': self.EN_1_4_9},
                                      {'version': '1.4.8', 'items': self.EN_1_4_8},
                                      {'version': '1.4.7', 'items': self.EN_1_4_7},
                                      {'version': '1.4.6', 'items': self.EN_1_4_6},
                                      {'version': '1.4.5', 'items': self.EN_1_4_5},
                                      {'version': '1.4.4', 'items': self.EN_1_4_4}])
        ru = self.tree_news(cfg, 'ru_RU')
        self.assertEqual(ru.notes(), [{'version': '1.4.16', 'items': self.RU_1_4_16},
                                      {'version': '1.4.15', 'items': self.RU_1_4_15},
                                      {'version': '1.4.14', 'items': self.RU_1_4_14},
                                      {'version': '1.4.13', 'items': self.RU_1_4_13},
                                      {'version': '1.4.12', 'items': self.RU_1_4_12},
                                      {'version': '1.4.11', 'items': self.RU_1_4_11},
                                      {'version': '1.4.10', 'items': self.RU_1_4_10},
                                      {'version': '1.4.9', 'items': self.RU_1_4_9},
                                      {'version': '1.4.8', 'items': self.RU_1_4_8},
                                      {'version': '1.4.7', 'items': self.RU_1_4_7},
                                      {'version': '1.4.6', 'items': self.RU_1_4_6},
                                      {'version': '1.4.5', 'items': self.RU_1_4_5},
                                      {'version': '1.4.4', 'items': self.RU_1_4_4}])
        for news in (en, ru):
            self.assertTrue(news.hasEarlier('1.4.4'))
            self.assertEqual([n['version'] for n in news.earlier('1.4.4', 1)], ['1.4.3'])
        en.markSeen('whatsnew')
        self.assertEqual(self.stored(), ('1.0.0', {'whatsnew': '1.4.16'}, '1.4.3'))
        self.assertEqual(en.lit, [])

    def test_an_update_from_1_4_2_seen(self):
        # 1.4.3 to 1.4.15 skipped: the sheet shows the lines of 1.4.16, 1.4.15, 1.4.14, 1.4.13, 1.4.12, 1.4.11, 1.4.10,
        # 1.4.9, 1.4.8, 1.4.7, 1.4.6, 1.4.5 and 1.4.4 above the three lines of 1.4.3 (BR-678), newest first (design
        # 4.6), and 1.4.2 sits below them behind "Earlier versions"
        cfg = self.config(platurum_terms_of_use_accepted=1, platurum_news_installed_from='1.0.0',
                          platurum_news_seen={'whatsnew': '1.4.2'}, platurum_whatsnew_from='1.4.1')
        en = self.tree_news(cfg, 'en_UK')
        self.assertEqual(en.lit, NODES)
        self.assertEqual(en.notes(), [{'version': '1.4.16', 'items': self.EN_1_4_16},
                                      {'version': '1.4.15', 'items': self.EN_1_4_15},
                                      {'version': '1.4.14', 'items': self.EN_1_4_14},
                                      {'version': '1.4.13', 'items': self.EN_1_4_13},
                                      {'version': '1.4.12', 'items': self.EN_1_4_12},
                                      {'version': '1.4.11', 'items': self.EN_1_4_11},
                                      {'version': '1.4.10', 'items': self.EN_1_4_10},
                                      {'version': '1.4.9', 'items': self.EN_1_4_9},
                                      {'version': '1.4.8', 'items': self.EN_1_4_8},
                                      {'version': '1.4.7', 'items': self.EN_1_4_7},
                                      {'version': '1.4.6', 'items': self.EN_1_4_6},
                                      {'version': '1.4.5', 'items': self.EN_1_4_5},
                                      {'version': '1.4.4', 'items': self.EN_1_4_4},
                                      {'version': '1.4.3', 'items': self.EN_1_4_3}])
        ru = self.tree_news(cfg, 'ru_RU')
        self.assertEqual(ru.notes(), [{'version': '1.4.16', 'items': self.RU_1_4_16},
                                      {'version': '1.4.15', 'items': self.RU_1_4_15},
                                      {'version': '1.4.14', 'items': self.RU_1_4_14},
                                      {'version': '1.4.13', 'items': self.RU_1_4_13},
                                      {'version': '1.4.12', 'items': self.RU_1_4_12},
                                      {'version': '1.4.11', 'items': self.RU_1_4_11},
                                      {'version': '1.4.10', 'items': self.RU_1_4_10},
                                      {'version': '1.4.9', 'items': self.RU_1_4_9},
                                      {'version': '1.4.8', 'items': self.RU_1_4_8},
                                      {'version': '1.4.7', 'items': self.RU_1_4_7},
                                      {'version': '1.4.6', 'items': self.RU_1_4_6},
                                      {'version': '1.4.5', 'items': self.RU_1_4_5},
                                      {'version': '1.4.4', 'items': self.RU_1_4_4},
                                      {'version': '1.4.3', 'items': self.RU_1_4_3}])
        for news in (en, ru):
            self.assertTrue(news.hasEarlier('1.4.3'))
            self.assertEqual([n['version'] for n in news.earlier('1.4.3', 1)], ['1.4.2'])
        en.markSeen('whatsnew')
        self.assertEqual(self.stored(), ('1.0.0', {'whatsnew': '1.4.16'}, '1.4.2'))
        self.assertEqual(en.lit, [])

    def test_an_update_from_1_4_1_seen(self):
        # 1.4.2 to 1.4.15 skipped: the sheet shows the lines of 1.4.16, 1.4.15, 1.4.14, 1.4.13, 1.4.12, 1.4.11, 1.4.10,
        # 1.4.9, 1.4.8, 1.4.7, 1.4.6, 1.4.5, 1.4.4 and 1.4.3 above the six lines of 1.4.2 (BR-674), newest first (design
        # 4.6), and 1.4.1 sits below them behind "Earlier versions"
        cfg = self.config(platurum_terms_of_use_accepted=1, platurum_news_installed_from='1.0.0',
                          platurum_news_seen={'whatsnew': '1.4.1'}, platurum_whatsnew_from='1.4.0')
        en = self.tree_news(cfg, 'en_UK')
        self.assertEqual(en.lit, NODES)
        self.assertEqual(en.notes(), [{'version': '1.4.16', 'items': self.EN_1_4_16},
                                      {'version': '1.4.15', 'items': self.EN_1_4_15},
                                      {'version': '1.4.14', 'items': self.EN_1_4_14},
                                      {'version': '1.4.13', 'items': self.EN_1_4_13},
                                      {'version': '1.4.12', 'items': self.EN_1_4_12},
                                      {'version': '1.4.11', 'items': self.EN_1_4_11},
                                      {'version': '1.4.10', 'items': self.EN_1_4_10},
                                      {'version': '1.4.9', 'items': self.EN_1_4_9},
                                      {'version': '1.4.8', 'items': self.EN_1_4_8},
                                      {'version': '1.4.7', 'items': self.EN_1_4_7},
                                      {'version': '1.4.6', 'items': self.EN_1_4_6},
                                      {'version': '1.4.5', 'items': self.EN_1_4_5},
                                      {'version': '1.4.4', 'items': self.EN_1_4_4},
                                      {'version': '1.4.3', 'items': self.EN_1_4_3},
                                      {'version': '1.4.2', 'items': self.EN_1_4_2}])
        ru = self.tree_news(cfg, 'ru_RU')
        self.assertEqual(ru.notes(), [{'version': '1.4.16', 'items': self.RU_1_4_16},
                                      {'version': '1.4.15', 'items': self.RU_1_4_15},
                                      {'version': '1.4.14', 'items': self.RU_1_4_14},
                                      {'version': '1.4.13', 'items': self.RU_1_4_13},
                                      {'version': '1.4.12', 'items': self.RU_1_4_12},
                                      {'version': '1.4.11', 'items': self.RU_1_4_11},
                                      {'version': '1.4.10', 'items': self.RU_1_4_10},
                                      {'version': '1.4.9', 'items': self.RU_1_4_9},
                                      {'version': '1.4.8', 'items': self.RU_1_4_8},
                                      {'version': '1.4.7', 'items': self.RU_1_4_7},
                                      {'version': '1.4.6', 'items': self.RU_1_4_6},
                                      {'version': '1.4.5', 'items': self.RU_1_4_5},
                                      {'version': '1.4.4', 'items': self.RU_1_4_4},
                                      {'version': '1.4.3', 'items': self.RU_1_4_3},
                                      {'version': '1.4.2', 'items': self.RU_1_4_2}])
        for news in (en, ru):
            self.assertTrue(news.hasEarlier('1.4.2'))
            self.assertEqual([n['version'] for n in news.earlier('1.4.2', 1)], ['1.4.1'])
        en.markSeen('whatsnew')
        self.assertEqual(self.stored(), ('1.0.0', {'whatsnew': '1.4.16'}, '1.4.1'))
        self.assertEqual(en.lit, [])

    def test_an_update_from_1_4_0_seen(self):
        # 1.4.1 to 1.4.15 skipped: the sheet shows the lines of 1.4.16, 1.4.15, 1.4.14, 1.4.13, 1.4.12, 1.4.11, 1.4.10,
        # 1.4.9, 1.4.8, 1.4.7, 1.4.6, 1.4.5, 1.4.4, 1.4.3 and 1.4.2 above the four lines of 1.4.1 (BR-661), newest first
        # (design 4.6), and 1.4.0 sits below them behind "Earlier versions"
        cfg = self.config(platurum_terms_of_use_accepted=1, platurum_news_installed_from='1.0.0',
                          platurum_news_seen={'whatsnew': '1.4.0'}, platurum_whatsnew_from='1.3.1')
        en = self.tree_news(cfg, 'en_UK')
        self.assertEqual(en.lit, NODES)
        self.assertEqual(en.notes(), [{'version': '1.4.16', 'items': self.EN_1_4_16},
                                      {'version': '1.4.15', 'items': self.EN_1_4_15},
                                      {'version': '1.4.14', 'items': self.EN_1_4_14},
                                      {'version': '1.4.13', 'items': self.EN_1_4_13},
                                      {'version': '1.4.12', 'items': self.EN_1_4_12},
                                      {'version': '1.4.11', 'items': self.EN_1_4_11},
                                      {'version': '1.4.10', 'items': self.EN_1_4_10},
                                      {'version': '1.4.9', 'items': self.EN_1_4_9},
                                      {'version': '1.4.8', 'items': self.EN_1_4_8},
                                      {'version': '1.4.7', 'items': self.EN_1_4_7},
                                      {'version': '1.4.6', 'items': self.EN_1_4_6},
                                      {'version': '1.4.5', 'items': self.EN_1_4_5},
                                      {'version': '1.4.4', 'items': self.EN_1_4_4},
                                      {'version': '1.4.3', 'items': self.EN_1_4_3},
                                      {'version': '1.4.2', 'items': self.EN_1_4_2},
                                      {'version': '1.4.1', 'items': self.EN_1_4_1}])
        ru = self.tree_news(cfg, 'ru_RU')
        self.assertEqual(ru.notes(), [{'version': '1.4.16', 'items': self.RU_1_4_16},
                                      {'version': '1.4.15', 'items': self.RU_1_4_15},
                                      {'version': '1.4.14', 'items': self.RU_1_4_14},
                                      {'version': '1.4.13', 'items': self.RU_1_4_13},
                                      {'version': '1.4.12', 'items': self.RU_1_4_12},
                                      {'version': '1.4.11', 'items': self.RU_1_4_11},
                                      {'version': '1.4.10', 'items': self.RU_1_4_10},
                                      {'version': '1.4.9', 'items': self.RU_1_4_9},
                                      {'version': '1.4.8', 'items': self.RU_1_4_8},
                                      {'version': '1.4.7', 'items': self.RU_1_4_7},
                                      {'version': '1.4.6', 'items': self.RU_1_4_6},
                                      {'version': '1.4.5', 'items': self.RU_1_4_5},
                                      {'version': '1.4.4', 'items': self.RU_1_4_4},
                                      {'version': '1.4.3', 'items': self.RU_1_4_3},
                                      {'version': '1.4.2', 'items': self.RU_1_4_2},
                                      {'version': '1.4.1', 'items': self.RU_1_4_1}])
        for news in (en, ru):
            self.assertTrue(news.hasEarlier('1.4.1'))
            self.assertEqual([n['version'] for n in news.earlier('1.4.1', 1)], ['1.4.0'])
        en.markSeen('whatsnew')
        self.assertEqual(self.stored(), ('1.0.0', {'whatsnew': '1.4.16'}, '1.4.0'))
        self.assertEqual(en.lit, [])

    def test_an_update_from_1_3_1_seen(self):
        # 1.4.0 to 1.4.15 skipped: the sheet shows the lines of 1.4.16, 1.4.15, 1.4.14, 1.4.13, 1.4.12, 1.4.11, 1.4.10,
        # 1.4.9, 1.4.8, 1.4.7, 1.4.6, 1.4.5, 1.4.4, 1.4.3, 1.4.2 and 1.4.1 above the five lines of 1.4.0 (BR-634),
        # newest first (design 4.6), and 1.3.1 sits below them behind "Earlier versions"
        cfg = self.config(platurum_terms_of_use_accepted=1, platurum_news_installed_from='1.0.0',
                          platurum_news_seen={'whatsnew': '1.3.1'}, platurum_whatsnew_from='1.3.0')
        en = self.tree_news(cfg, 'en_UK')
        self.assertEqual(en.lit, NODES)
        self.assertEqual(en.notes(), [{'version': '1.4.16', 'items': self.EN_1_4_16},
                                      {'version': '1.4.15', 'items': self.EN_1_4_15},
                                      {'version': '1.4.14', 'items': self.EN_1_4_14},
                                      {'version': '1.4.13', 'items': self.EN_1_4_13},
                                      {'version': '1.4.12', 'items': self.EN_1_4_12},
                                      {'version': '1.4.11', 'items': self.EN_1_4_11},
                                      {'version': '1.4.10', 'items': self.EN_1_4_10},
                                      {'version': '1.4.9', 'items': self.EN_1_4_9},
                                      {'version': '1.4.8', 'items': self.EN_1_4_8},
                                      {'version': '1.4.7', 'items': self.EN_1_4_7},
                                      {'version': '1.4.6', 'items': self.EN_1_4_6},
                                      {'version': '1.4.5', 'items': self.EN_1_4_5},
                                      {'version': '1.4.4', 'items': self.EN_1_4_4},
                                      {'version': '1.4.3', 'items': self.EN_1_4_3},
                                      {'version': '1.4.2', 'items': self.EN_1_4_2},
                                      {'version': '1.4.1', 'items': self.EN_1_4_1},
                                      {'version': '1.4.0', 'items': self.EN_1_4_0}])
        ru = self.tree_news(cfg, 'ru_RU')
        self.assertEqual(ru.notes(), [{'version': '1.4.16', 'items': self.RU_1_4_16},
                                      {'version': '1.4.15', 'items': self.RU_1_4_15},
                                      {'version': '1.4.14', 'items': self.RU_1_4_14},
                                      {'version': '1.4.13', 'items': self.RU_1_4_13},
                                      {'version': '1.4.12', 'items': self.RU_1_4_12},
                                      {'version': '1.4.11', 'items': self.RU_1_4_11},
                                      {'version': '1.4.10', 'items': self.RU_1_4_10},
                                      {'version': '1.4.9', 'items': self.RU_1_4_9},
                                      {'version': '1.4.8', 'items': self.RU_1_4_8},
                                      {'version': '1.4.7', 'items': self.RU_1_4_7},
                                      {'version': '1.4.6', 'items': self.RU_1_4_6},
                                      {'version': '1.4.5', 'items': self.RU_1_4_5},
                                      {'version': '1.4.4', 'items': self.RU_1_4_4},
                                      {'version': '1.4.3', 'items': self.RU_1_4_3},
                                      {'version': '1.4.2', 'items': self.RU_1_4_2},
                                      {'version': '1.4.1', 'items': self.RU_1_4_1},
                                      {'version': '1.4.0', 'items': self.RU_1_4_0}])
        for news in (en, ru):
            self.assertTrue(news.hasEarlier('1.4.0'))
            self.assertEqual([n['version'] for n in news.earlier('1.4.0', 1)], ['1.3.1'])
        en.markSeen('whatsnew')
        self.assertEqual(self.stored(), ('1.0.0', {'whatsnew': '1.4.16'}, '1.3.1'))
        self.assertEqual(en.lit, [])

    def test_an_update_from_1_3_0_seen(self):
        # 1.3.1 to 1.4.15 skipped: the sheet shows the lines of 1.4.16, 1.4.15, 1.4.14, 1.4.13, 1.4.12, 1.4.11, 1.4.10,
        # 1.4.9, 1.4.8, 1.4.7, 1.4.6, 1.4.5, 1.4.4, 1.4.3, 1.4.2, 1.4.1 and 1.4.0 above the four lines of 1.3.1
        # (BR-628), newest first (design 4.6), and 1.3.0 sits below them behind "Earlier versions"
        cfg = self.config(platurum_terms_of_use_accepted=1, platurum_news_installed_from='1.0.0',
                          platurum_news_seen={'whatsnew': '1.3.0'}, platurum_whatsnew_from='1.2.1')
        en = self.tree_news(cfg, 'en_UK')
        self.assertEqual(en.lit, NODES)
        self.assertEqual(en.notes(), [{'version': '1.4.16', 'items': self.EN_1_4_16},
                                      {'version': '1.4.15', 'items': self.EN_1_4_15},
                                      {'version': '1.4.14', 'items': self.EN_1_4_14},
                                      {'version': '1.4.13', 'items': self.EN_1_4_13},
                                      {'version': '1.4.12', 'items': self.EN_1_4_12},
                                      {'version': '1.4.11', 'items': self.EN_1_4_11},
                                      {'version': '1.4.10', 'items': self.EN_1_4_10},
                                      {'version': '1.4.9', 'items': self.EN_1_4_9},
                                      {'version': '1.4.8', 'items': self.EN_1_4_8},
                                      {'version': '1.4.7', 'items': self.EN_1_4_7},
                                      {'version': '1.4.6', 'items': self.EN_1_4_6},
                                      {'version': '1.4.5', 'items': self.EN_1_4_5},
                                      {'version': '1.4.4', 'items': self.EN_1_4_4},
                                      {'version': '1.4.3', 'items': self.EN_1_4_3},
                                      {'version': '1.4.2', 'items': self.EN_1_4_2},
                                      {'version': '1.4.1', 'items': self.EN_1_4_1},
                                      {'version': '1.4.0', 'items': self.EN_1_4_0},
                                      {'version': '1.3.1', 'items': self.EN_1_3_1}])
        ru = self.tree_news(cfg, 'ru_RU')
        self.assertEqual(ru.notes(), [{'version': '1.4.16', 'items': self.RU_1_4_16},
                                      {'version': '1.4.15', 'items': self.RU_1_4_15},
                                      {'version': '1.4.14', 'items': self.RU_1_4_14},
                                      {'version': '1.4.13', 'items': self.RU_1_4_13},
                                      {'version': '1.4.12', 'items': self.RU_1_4_12},
                                      {'version': '1.4.11', 'items': self.RU_1_4_11},
                                      {'version': '1.4.10', 'items': self.RU_1_4_10},
                                      {'version': '1.4.9', 'items': self.RU_1_4_9},
                                      {'version': '1.4.8', 'items': self.RU_1_4_8},
                                      {'version': '1.4.7', 'items': self.RU_1_4_7},
                                      {'version': '1.4.6', 'items': self.RU_1_4_6},
                                      {'version': '1.4.5', 'items': self.RU_1_4_5},
                                      {'version': '1.4.4', 'items': self.RU_1_4_4},
                                      {'version': '1.4.3', 'items': self.RU_1_4_3},
                                      {'version': '1.4.2', 'items': self.RU_1_4_2},
                                      {'version': '1.4.1', 'items': self.RU_1_4_1},
                                      {'version': '1.4.0', 'items': self.RU_1_4_0},
                                      {'version': '1.3.1', 'items': self.RU_1_3_1}])
        for news in (en, ru):
            self.assertTrue(news.hasEarlier('1.3.1'))
            self.assertEqual([n['version'] for n in news.earlier('1.3.1', 1)], ['1.3.0'])
        en.markSeen('whatsnew')
        self.assertEqual(self.stored(), ('1.0.0', {'whatsnew': '1.4.16'}, '1.3.0'))
        self.assertEqual(en.lit, [])

    def test_an_update_from_1_2_1_seen(self):
        # 1.3.0 to 1.4.15 skipped: the sheet shows the lines of 1.4.16, 1.4.15, 1.4.14, 1.4.13, 1.4.12, 1.4.11, 1.4.10,
        # 1.4.9, 1.4.8, 1.4.7, 1.4.6, 1.4.5, 1.4.4, 1.4.3, 1.4.2, 1.4.1, 1.4.0 and 1.3.1 above the three lines of 1.3.0
        # (BR-609), newest first (design 4.6), and 1.2.1 sits below them behind "Earlier versions"
        cfg = self.config(platurum_terms_of_use_accepted=1, platurum_news_installed_from='1.0.0',
                          platurum_news_seen={'whatsnew': '1.2.1'}, platurum_whatsnew_from='1.2.0')
        en = self.tree_news(cfg, 'en_UK')
        self.assertEqual(en.lit, NODES)
        self.assertEqual(en.notes(), [{'version': '1.4.16', 'items': self.EN_1_4_16},
                                      {'version': '1.4.15', 'items': self.EN_1_4_15},
                                      {'version': '1.4.14', 'items': self.EN_1_4_14},
                                      {'version': '1.4.13', 'items': self.EN_1_4_13},
                                      {'version': '1.4.12', 'items': self.EN_1_4_12},
                                      {'version': '1.4.11', 'items': self.EN_1_4_11},
                                      {'version': '1.4.10', 'items': self.EN_1_4_10},
                                      {'version': '1.4.9', 'items': self.EN_1_4_9},
                                      {'version': '1.4.8', 'items': self.EN_1_4_8},
                                      {'version': '1.4.7', 'items': self.EN_1_4_7},
                                      {'version': '1.4.6', 'items': self.EN_1_4_6},
                                      {'version': '1.4.5', 'items': self.EN_1_4_5},
                                      {'version': '1.4.4', 'items': self.EN_1_4_4},
                                      {'version': '1.4.3', 'items': self.EN_1_4_3},
                                      {'version': '1.4.2', 'items': self.EN_1_4_2},
                                      {'version': '1.4.1', 'items': self.EN_1_4_1},
                                      {'version': '1.4.0', 'items': self.EN_1_4_0},
                                      {'version': '1.3.1', 'items': self.EN_1_3_1},
                                      {'version': '1.3.0', 'items': self.EN_1_3_0}])
        ru = self.tree_news(cfg, 'ru_RU')
        self.assertEqual(ru.notes(), [{'version': '1.4.16', 'items': self.RU_1_4_16},
                                      {'version': '1.4.15', 'items': self.RU_1_4_15},
                                      {'version': '1.4.14', 'items': self.RU_1_4_14},
                                      {'version': '1.4.13', 'items': self.RU_1_4_13},
                                      {'version': '1.4.12', 'items': self.RU_1_4_12},
                                      {'version': '1.4.11', 'items': self.RU_1_4_11},
                                      {'version': '1.4.10', 'items': self.RU_1_4_10},
                                      {'version': '1.4.9', 'items': self.RU_1_4_9},
                                      {'version': '1.4.8', 'items': self.RU_1_4_8},
                                      {'version': '1.4.7', 'items': self.RU_1_4_7},
                                      {'version': '1.4.6', 'items': self.RU_1_4_6},
                                      {'version': '1.4.5', 'items': self.RU_1_4_5},
                                      {'version': '1.4.4', 'items': self.RU_1_4_4},
                                      {'version': '1.4.3', 'items': self.RU_1_4_3},
                                      {'version': '1.4.2', 'items': self.RU_1_4_2},
                                      {'version': '1.4.1', 'items': self.RU_1_4_1},
                                      {'version': '1.4.0', 'items': self.RU_1_4_0},
                                      {'version': '1.3.1', 'items': self.RU_1_3_1},
                                      {'version': '1.3.0', 'items': self.RU_1_3_0}])
        for news in (en, ru):
            self.assertTrue(news.hasEarlier('1.3.0'))
            self.assertEqual([n['version'] for n in news.earlier('1.3.0', 1)], ['1.2.1'])
        en.markSeen('whatsnew')
        self.assertEqual(self.stored(), ('1.0.0', {'whatsnew': '1.4.16'}, '1.2.1'))
        self.assertEqual(en.lit, [])

    def test_an_update_from_1_2_0_seen(self):
        # 1.2.1 to 1.4.15 skipped: the sheet shows the lines of 1.4.16, 1.4.15, 1.4.14, 1.4.13, 1.4.12, 1.4.11, 1.4.10,
        # 1.4.9, 1.4.8, 1.4.7, 1.4.6, 1.4.5, 1.4.4, 1.4.3, 1.4.2, 1.4.1, 1.4.0, 1.3.1 and 1.3.0 above the four lines of
        # 1.2.1 (BR-604), newest first (design 4.6), and 1.2.0 sits below them behind "Earlier versions"
        cfg = self.config(platurum_terms_of_use_accepted=1, platurum_news_installed_from='1.0.0',
                          platurum_news_seen={'whatsnew': '1.2.0'}, platurum_whatsnew_from='1.1.2')
        en = self.tree_news(cfg, 'en_UK')
        self.assertEqual(en.lit, NODES)
        self.assertEqual(en.notes(), [{'version': '1.4.16', 'items': self.EN_1_4_16},
                                      {'version': '1.4.15', 'items': self.EN_1_4_15},
                                      {'version': '1.4.14', 'items': self.EN_1_4_14},
                                      {'version': '1.4.13', 'items': self.EN_1_4_13},
                                      {'version': '1.4.12', 'items': self.EN_1_4_12},
                                      {'version': '1.4.11', 'items': self.EN_1_4_11},
                                      {'version': '1.4.10', 'items': self.EN_1_4_10},
                                      {'version': '1.4.9', 'items': self.EN_1_4_9},
                                      {'version': '1.4.8', 'items': self.EN_1_4_8},
                                      {'version': '1.4.7', 'items': self.EN_1_4_7},
                                      {'version': '1.4.6', 'items': self.EN_1_4_6},
                                      {'version': '1.4.5', 'items': self.EN_1_4_5},
                                      {'version': '1.4.4', 'items': self.EN_1_4_4},
                                      {'version': '1.4.3', 'items': self.EN_1_4_3},
                                      {'version': '1.4.2', 'items': self.EN_1_4_2},
                                      {'version': '1.4.1', 'items': self.EN_1_4_1},
                                      {'version': '1.4.0', 'items': self.EN_1_4_0},
                                      {'version': '1.3.1', 'items': self.EN_1_3_1},
                                      {'version': '1.3.0', 'items': self.EN_1_3_0},
                                      {'version': '1.2.1', 'items': self.EN_1_2_1}])
        ru = self.tree_news(cfg, 'ru_RU')
        self.assertEqual(ru.notes(), [{'version': '1.4.16', 'items': self.RU_1_4_16},
                                      {'version': '1.4.15', 'items': self.RU_1_4_15},
                                      {'version': '1.4.14', 'items': self.RU_1_4_14},
                                      {'version': '1.4.13', 'items': self.RU_1_4_13},
                                      {'version': '1.4.12', 'items': self.RU_1_4_12},
                                      {'version': '1.4.11', 'items': self.RU_1_4_11},
                                      {'version': '1.4.10', 'items': self.RU_1_4_10},
                                      {'version': '1.4.9', 'items': self.RU_1_4_9},
                                      {'version': '1.4.8', 'items': self.RU_1_4_8},
                                      {'version': '1.4.7', 'items': self.RU_1_4_7},
                                      {'version': '1.4.6', 'items': self.RU_1_4_6},
                                      {'version': '1.4.5', 'items': self.RU_1_4_5},
                                      {'version': '1.4.4', 'items': self.RU_1_4_4},
                                      {'version': '1.4.3', 'items': self.RU_1_4_3},
                                      {'version': '1.4.2', 'items': self.RU_1_4_2},
                                      {'version': '1.4.1', 'items': self.RU_1_4_1},
                                      {'version': '1.4.0', 'items': self.RU_1_4_0},
                                      {'version': '1.3.1', 'items': self.RU_1_3_1},
                                      {'version': '1.3.0', 'items': self.RU_1_3_0},
                                      {'version': '1.2.1', 'items': self.RU_1_2_1}])
        for news in (en, ru):
            self.assertTrue(news.hasEarlier('1.2.1'))
            self.assertEqual([n['version'] for n in news.earlier('1.2.1', 1)], ['1.2.0'])
        en.markSeen('whatsnew')
        self.assertEqual(self.stored(), ('1.0.0', {'whatsnew': '1.4.16'}, '1.2.0'))
        self.assertEqual(en.lit, [])

    def test_an_update_from_1_1_2_seen(self):
        # 1.2.0 to 1.4.15 skipped: the sheet shows 1.4.16, 1.4.15, 1.4.14, 1.4.13, 1.4.12, 1.4.11, 1.4.10, 1.4.9, 1.4.8,
        # 1.4.7, 1.4.6, 1.4.5, 1.4.4, 1.4.3, 1.4.2, 1.4.1, 1.4.0, 1.3.1, 1.3.0, 1.2.1 and 1.2.0, newest first (design
        # 4.6)
        cfg = self.config(platurum_terms_of_use_accepted=1, platurum_news_installed_from='1.0.0',
                          platurum_news_seen={'whatsnew': '1.1.2'}, platurum_whatsnew_from='1.1.1')
        news = self.tree_news(cfg, 'en_UK')
        self.assertEqual(news.lit, NODES)
        # read from en.txt (else left out)
        self.assertEqual([n['version'] for n in news.notes()],
                         ['1.4.16', '1.4.15', '1.4.14', '1.4.13', '1.4.12', '1.4.11', '1.4.10', '1.4.9', '1.4.8',
                          '1.4.7', '1.4.6', '1.4.5', '1.4.4', '1.4.3', '1.4.2', '1.4.1', '1.4.0', '1.3.1', '1.3.0',
                          '1.2.1', '1.2.0'])
        self.assertEqual([n['version'] for n in self.tree_news(cfg, 'ru_RU').notes()],
                         ['1.4.16', '1.4.15', '1.4.14', '1.4.13', '1.4.12', '1.4.11', '1.4.10', '1.4.9', '1.4.8',
                          '1.4.7', '1.4.6', '1.4.5', '1.4.4', '1.4.3', '1.4.2', '1.4.1', '1.4.0', '1.3.1', '1.3.0',
                          '1.2.1', '1.2.0'])
        news.markSeen('whatsnew')
        self.assertEqual(self.stored(), ('1.0.0', {'whatsnew': '1.4.16'}, '1.1.2'))
        self.assertEqual(news.lit, [])

    def test_an_update_from_1_1_1_seen(self):
        # 1.1.2 to 1.4.15 skipped: the sheet shows 1.4.16, 1.4.15, 1.4.14, 1.4.13, 1.4.12, 1.4.11, 1.4.10, 1.4.9, 1.4.8,
        # 1.4.7, 1.4.6, 1.4.5, 1.4.4, 1.4.3, 1.4.2, 1.4.1, 1.4.0, 1.3.1, 1.3.0, 1.2.1, 1.2.0 and 1.1.2, newest first
        # (design 4.6)
        cfg = self.config(platurum_terms_of_use_accepted=1, platurum_news_installed_from='1.0.0',
                          platurum_news_seen={'whatsnew': '1.1.1'}, platurum_whatsnew_from='1.1.0')
        news = self.tree_news(cfg, 'en_UK')
        self.assertEqual(news.lit, NODES)
        self.assertEqual([n['version'] for n in news.notes()],
                         ['1.4.16', '1.4.15', '1.4.14', '1.4.13', '1.4.12', '1.4.11', '1.4.10', '1.4.9', '1.4.8',
                          '1.4.7', '1.4.6', '1.4.5', '1.4.4', '1.4.3', '1.4.2', '1.4.1', '1.4.0', '1.3.1', '1.3.0',
                          '1.2.1', '1.2.0', '1.1.2'])
        self.assertEqual([n['version'] for n in self.tree_news(cfg, 'ru_RU').notes()],
                         ['1.4.16', '1.4.15', '1.4.14', '1.4.13', '1.4.12', '1.4.11', '1.4.10', '1.4.9', '1.4.8',
                          '1.4.7', '1.4.6', '1.4.5', '1.4.4', '1.4.3', '1.4.2', '1.4.1', '1.4.0', '1.3.1', '1.3.0',
                          '1.2.1', '1.2.0', '1.1.2'])
        news.markSeen('whatsnew')
        self.assertEqual(self.stored(), ('1.0.0', {'whatsnew': '1.4.16'}, '1.1.1'))
        self.assertEqual(news.lit, [])

    def test_an_update_from_1_1_0_seen(self):
        # 1.1.1 to 1.4.15 skipped: the sheet shows 1.4.16, 1.4.15, 1.4.14, 1.4.13, 1.4.12, 1.4.11, 1.4.10, 1.4.9, 1.4.8,
        # 1.4.7, 1.4.6, 1.4.5, 1.4.4, 1.4.3, 1.4.2, 1.4.1, 1.4.0, 1.3.1, 1.3.0, 1.2.1, 1.2.0, 1.1.2 and 1.1.1, newest
        # first (design 4.6)
        cfg = self.config(platurum_terms_of_use_accepted=1, platurum_news_installed_from='1.0.0',
                          platurum_news_seen={'whatsnew': '1.1.0'}, platurum_whatsnew_from='1.0.4')
        news = self.tree_news(cfg, 'en_UK')
        self.assertEqual(news.lit, NODES)
        self.assertEqual([n['version'] for n in news.notes()],
                         ['1.4.16', '1.4.15', '1.4.14', '1.4.13', '1.4.12', '1.4.11', '1.4.10', '1.4.9', '1.4.8',
                          '1.4.7', '1.4.6', '1.4.5', '1.4.4', '1.4.3', '1.4.2', '1.4.1', '1.4.0', '1.3.1', '1.3.0',
                          '1.2.1', '1.2.0', '1.1.2', '1.1.1'])
        self.assertEqual([n['version'] for n in self.tree_news(cfg, 'ru_RU').notes()],
                         ['1.4.16', '1.4.15', '1.4.14', '1.4.13', '1.4.12', '1.4.11', '1.4.10', '1.4.9', '1.4.8',
                          '1.4.7', '1.4.6', '1.4.5', '1.4.4', '1.4.3', '1.4.2', '1.4.1', '1.4.0', '1.3.1', '1.3.0',
                          '1.2.1', '1.2.0', '1.1.2', '1.1.1'])
        news.markSeen('whatsnew')
        self.assertEqual(self.stored(), ('1.0.0', {'whatsnew': '1.4.16'}, '1.1.0'))
        self.assertEqual(news.lit, [])

    def test_an_update_from_1_0_4_seen(self):
        # 1.1.0 to 1.4.15 skipped: the sheet shows 1.4.16, 1.4.15, 1.4.14, 1.4.13, 1.4.12, 1.4.11, 1.4.10, 1.4.9, 1.4.8,
        # 1.4.7, 1.4.6, 1.4.5, 1.4.4, 1.4.3, 1.4.2, 1.4.1, 1.4.0, 1.3.1, 1.3.0, 1.2.1, 1.2.0, 1.1.2, 1.1.1 and 1.1.0,
        # newest first (design 4.6)
        cfg = self.config(platurum_terms_of_use_accepted=1, platurum_news_installed_from='1.0.0',
                          platurum_news_seen={'whatsnew': '1.0.4'}, platurum_whatsnew_from='1.0.3')
        news = self.tree_news(cfg, 'en_UK')
        self.assertEqual(news.lit, NODES)
        self.assertEqual([n['version'] for n in news.notes()],
                         ['1.4.16', '1.4.15', '1.4.14', '1.4.13', '1.4.12', '1.4.11', '1.4.10', '1.4.9', '1.4.8',
                          '1.4.7', '1.4.6', '1.4.5', '1.4.4', '1.4.3', '1.4.2', '1.4.1', '1.4.0', '1.3.1', '1.3.0',
                          '1.2.1', '1.2.0', '1.1.2', '1.1.1', '1.1.0'])
        self.assertEqual([n['version'] for n in self.tree_news(cfg, 'ru_RU').notes()],
                         ['1.4.16', '1.4.15', '1.4.14', '1.4.13', '1.4.12', '1.4.11', '1.4.10', '1.4.9', '1.4.8',
                          '1.4.7', '1.4.6', '1.4.5', '1.4.4', '1.4.3', '1.4.2', '1.4.1', '1.4.0', '1.3.1', '1.3.0',
                          '1.2.1', '1.2.0', '1.1.2', '1.1.1', '1.1.0'])
        news.markSeen('whatsnew')
        self.assertEqual(self.stored(), ('1.0.0', {'whatsnew': '1.4.16'}, '1.0.4'))
        self.assertEqual(news.lit, [])

    def test_an_update_from_1_0_3_seen(self):
        # 1.0.4 to 1.4.15 skipped: the sheet shows 1.4.16, 1.4.15, 1.4.14, 1.4.13, 1.4.12, 1.4.11, 1.4.10, 1.4.9, 1.4.8,
        # 1.4.7, 1.4.6, 1.4.5, 1.4.4, 1.4.3, 1.4.2, 1.4.1, 1.4.0, 1.3.1, 1.3.0, 1.2.1, 1.2.0, 1.1.2, 1.1.1, 1.1.0 and
        # 1.0.4, newest first (design 4.6)
        cfg = self.config(platurum_terms_of_use_accepted=1, platurum_news_installed_from='1.0.0',
                          platurum_news_seen={'whatsnew': '1.0.3'}, platurum_whatsnew_from='1.0.2')
        news = self.tree_news(cfg, 'en_UK')
        self.assertEqual(news.lit, NODES)
        self.assertEqual([n['version'] for n in news.notes()],
                         ['1.4.16', '1.4.15', '1.4.14', '1.4.13', '1.4.12', '1.4.11', '1.4.10', '1.4.9', '1.4.8',
                          '1.4.7', '1.4.6', '1.4.5', '1.4.4', '1.4.3', '1.4.2', '1.4.1', '1.4.0', '1.3.1', '1.3.0',
                          '1.2.1', '1.2.0', '1.1.2', '1.1.1', '1.1.0', '1.0.4'])
        self.assertEqual([n['version'] for n in self.tree_news(cfg, 'ru_RU').notes()],
                         ['1.4.16', '1.4.15', '1.4.14', '1.4.13', '1.4.12', '1.4.11', '1.4.10', '1.4.9', '1.4.8',
                          '1.4.7', '1.4.6', '1.4.5', '1.4.4', '1.4.3', '1.4.2', '1.4.1', '1.4.0', '1.3.1', '1.3.0',
                          '1.2.1', '1.2.0', '1.1.2', '1.1.1', '1.1.0', '1.0.4'])
        news.markSeen('whatsnew')
        self.assertEqual(self.stored(), ('1.0.0', {'whatsnew': '1.4.16'}, '1.0.3'))
        self.assertEqual(news.lit, [])

    def test_an_update_from_1_0_2_seen(self):
        # 1.0.3 to 1.4.15 skipped: the sheet shows 1.4.16, 1.4.15, 1.4.14, 1.4.13, 1.4.12, 1.4.11, 1.4.10, 1.4.9, 1.4.8,
        # 1.4.7, 1.4.6, 1.4.5, 1.4.4, 1.4.3, 1.4.2, 1.4.1, 1.4.0, 1.3.1, 1.3.0, 1.2.1, 1.2.0, 1.1.2, 1.1.1, 1.1.0, 1.0.4
        # and 1.0.3, newest first (design 4.6)
        cfg = self.config(platurum_terms_of_use_accepted=1, platurum_news_installed_from='1.0.0',
                          platurum_news_seen={'whatsnew': '1.0.2'}, platurum_whatsnew_from='1.0.1')
        news = self.tree_news(cfg, 'en_UK')
        self.assertEqual(news.lit, NODES)
        self.assertEqual([n['version'] for n in news.notes()],
                         ['1.4.16', '1.4.15', '1.4.14', '1.4.13', '1.4.12', '1.4.11', '1.4.10', '1.4.9', '1.4.8',
                          '1.4.7', '1.4.6', '1.4.5', '1.4.4', '1.4.3', '1.4.2', '1.4.1', '1.4.0', '1.3.1', '1.3.0',
                          '1.2.1', '1.2.0', '1.1.2', '1.1.1', '1.1.0', '1.0.4', '1.0.3'])
        self.assertEqual([n['version'] for n in self.tree_news(cfg, 'ru_RU').notes()],
                         ['1.4.16', '1.4.15', '1.4.14', '1.4.13', '1.4.12', '1.4.11', '1.4.10', '1.4.9', '1.4.8',
                          '1.4.7', '1.4.6', '1.4.5', '1.4.4', '1.4.3', '1.4.2', '1.4.1', '1.4.0', '1.3.1', '1.3.0',
                          '1.2.1', '1.2.0', '1.1.2', '1.1.1', '1.1.0', '1.0.4', '1.0.3'])
        news.markSeen('whatsnew')
        self.assertEqual(self.stored(), ('1.0.0', {'whatsnew': '1.4.16'}, '1.0.2'))
        self.assertEqual(news.lit, [])

    def test_an_update_from_1_0_1_seen(self):
        # 1.0.2 to 1.4.15 skipped: the sheet shows 1.4.16, 1.4.15, 1.4.14, 1.4.13, 1.4.12, 1.4.11, 1.4.10, 1.4.9, 1.4.8,
        # 1.4.7, 1.4.6, 1.4.5, 1.4.4, 1.4.3, 1.4.2, 1.4.1, 1.4.0, 1.3.1, 1.3.0, 1.2.1, 1.2.0, 1.1.2, 1.1.1, 1.1.0,
        # 1.0.4, 1.0.3 and 1.0.2, newest first (design 4.6)
        cfg = self.config(platurum_terms_of_use_accepted=1, platurum_news_installed_from='1.0.0',
                          platurum_news_seen={'whatsnew': '1.0.1'}, platurum_whatsnew_from='1.0.0')
        news = self.tree_news(cfg, 'en_UK')
        self.assertEqual(news.lit, NODES)
        self.assertEqual([n['version'] for n in news.notes()],
                         ['1.4.16', '1.4.15', '1.4.14', '1.4.13', '1.4.12', '1.4.11', '1.4.10', '1.4.9', '1.4.8',
                          '1.4.7', '1.4.6', '1.4.5', '1.4.4', '1.4.3', '1.4.2', '1.4.1', '1.4.0', '1.3.1', '1.3.0',
                          '1.2.1', '1.2.0', '1.1.2', '1.1.1', '1.1.0', '1.0.4', '1.0.3', '1.0.2'])
        self.assertEqual([n['version'] for n in self.tree_news(cfg, 'ru_RU').notes()],
                         ['1.4.16', '1.4.15', '1.4.14', '1.4.13', '1.4.12', '1.4.11', '1.4.10', '1.4.9', '1.4.8',
                          '1.4.7', '1.4.6', '1.4.5', '1.4.4', '1.4.3', '1.4.2', '1.4.1', '1.4.0', '1.3.1', '1.3.0',
                          '1.2.1', '1.2.0', '1.1.2', '1.1.1', '1.1.0', '1.0.4', '1.0.3', '1.0.2'])
        news.markSeen('whatsnew')
        self.assertEqual(self.stored(), ('1.0.0', {'whatsnew': '1.4.16'}, '1.0.1'))
        self.assertEqual(news.lit, [])

    def test_earlier_versions_of_the_tree(self):
        # BR-263, acceptance 1 on the notes the APK bundles: below each version all the older ones down to
        # 1.0.1, newest first, then nothing
        cfg = self.config(platurum_terms_of_use_accepted=1, platurum_news_installed_from='1.0.0',
                          platurum_news_seen={'whatsnew': '1.4.15'}, platurum_whatsnew_from='1.4.14')
        for lang in ('en_UK', 'ru_RU'):
            with self.subTest(lang=lang):
                news = self.tree_news(cfg, lang)
                self.assertTrue(news.hasEarlier('1.4.16'))
                self.assertEqual([n['version'] for n in news.earlier('1.4.16', 5)],
                                 ['1.4.15', '1.4.14', '1.4.13', '1.4.12', '1.4.11'])
                self.assertTrue(news.hasEarlier('1.4.15'))
                self.assertEqual([n['version'] for n in news.earlier('1.4.15', 5)],
                                 ['1.4.14', '1.4.13', '1.4.12', '1.4.11', '1.4.10'])
                self.assertTrue(news.hasEarlier('1.4.14'))
                self.assertEqual([n['version'] for n in news.earlier('1.4.14', 5)],
                                 ['1.4.13', '1.4.12', '1.4.11', '1.4.10', '1.4.9'])
                self.assertTrue(news.hasEarlier('1.4.13'))
                self.assertEqual([n['version'] for n in news.earlier('1.4.13', 5)],
                                 ['1.4.12', '1.4.11', '1.4.10', '1.4.9', '1.4.8'])
                self.assertTrue(news.hasEarlier('1.4.12'))
                self.assertEqual([n['version'] for n in news.earlier('1.4.12', 5)],
                                 ['1.4.11', '1.4.10', '1.4.9', '1.4.8', '1.4.7'])
                self.assertTrue(news.hasEarlier('1.4.11'))
                self.assertEqual([n['version'] for n in news.earlier('1.4.11', 5)],
                                 ['1.4.10', '1.4.9', '1.4.8', '1.4.7', '1.4.6'])
                self.assertTrue(news.hasEarlier('1.4.10'))
                self.assertEqual([n['version'] for n in news.earlier('1.4.10', 5)],
                                 ['1.4.9', '1.4.8', '1.4.7', '1.4.6', '1.4.5'])
                self.assertTrue(news.hasEarlier('1.4.9'))
                self.assertEqual([n['version'] for n in news.earlier('1.4.9', 5)],
                                 ['1.4.8', '1.4.7', '1.4.6', '1.4.5', '1.4.4'])
                self.assertTrue(news.hasEarlier('1.4.8'))
                self.assertEqual([n['version'] for n in news.earlier('1.4.8', 5)],
                                 ['1.4.7', '1.4.6', '1.4.5', '1.4.4', '1.4.3'])
                self.assertTrue(news.hasEarlier('1.4.7'))
                self.assertEqual([n['version'] for n in news.earlier('1.4.7', 5)],
                                 ['1.4.6', '1.4.5', '1.4.4', '1.4.3', '1.4.2'])
                self.assertTrue(news.hasEarlier('1.4.6'))
                self.assertEqual([n['version'] for n in news.earlier('1.4.6', 5)],
                                 ['1.4.5', '1.4.4', '1.4.3', '1.4.2', '1.4.1'])
                self.assertTrue(news.hasEarlier('1.4.5'))
                self.assertEqual([n['version'] for n in news.earlier('1.4.5', 5)],
                                 ['1.4.4', '1.4.3', '1.4.2', '1.4.1', '1.4.0'])
                self.assertTrue(news.hasEarlier('1.4.4'))
                self.assertEqual([n['version'] for n in news.earlier('1.4.4', 5)],
                                 ['1.4.3', '1.4.2', '1.4.1', '1.4.0', '1.3.1'])
                self.assertTrue(news.hasEarlier('1.4.3'))
                self.assertEqual([n['version'] for n in news.earlier('1.4.3', 5)],
                                 ['1.4.2', '1.4.1', '1.4.0', '1.3.1', '1.3.0'])
                self.assertTrue(news.hasEarlier('1.4.2'))
                self.assertEqual([n['version'] for n in news.earlier('1.4.2', 5)],
                                 ['1.4.1', '1.4.0', '1.3.1', '1.3.0', '1.2.1'])
                self.assertTrue(news.hasEarlier('1.4.1'))
                self.assertEqual([n['version'] for n in news.earlier('1.4.1', 5)],
                                 ['1.4.0', '1.3.1', '1.3.0', '1.2.1', '1.2.0'])
                self.assertTrue(news.hasEarlier('1.4.0'))
                self.assertEqual([n['version'] for n in news.earlier('1.4.0', 5)],
                                 ['1.3.1', '1.3.0', '1.2.1', '1.2.0', '1.1.2'])
                self.assertTrue(news.hasEarlier('1.3.1'))
                self.assertEqual([n['version'] for n in news.earlier('1.3.1', 5)],
                                 ['1.3.0', '1.2.1', '1.2.0', '1.1.2', '1.1.1'])
                self.assertTrue(news.hasEarlier('1.3.0'))
                self.assertEqual([n['version'] for n in news.earlier('1.3.0', 5)],
                                 ['1.2.1', '1.2.0', '1.1.2', '1.1.1', '1.1.0'])
                self.assertTrue(news.hasEarlier('1.2.1'))
                self.assertEqual([n['version'] for n in news.earlier('1.2.1', 5)],
                                 ['1.2.0', '1.1.2', '1.1.1', '1.1.0', '1.0.4'])
                self.assertTrue(news.hasEarlier('1.2.0'))
                self.assertEqual([n['version'] for n in news.earlier('1.2.0', 5)],
                                 ['1.1.2', '1.1.1', '1.1.0', '1.0.4', '1.0.3'])
                self.assertEqual([n['version'] for n in news.earlier('1.1.2', 5)],
                                 ['1.1.1', '1.1.0', '1.0.4', '1.0.3', '1.0.2'])
                self.assertEqual([n['version'] for n in news.earlier('1.1.1', 5)],
                                 ['1.1.0', '1.0.4', '1.0.3', '1.0.2', '1.0.1'])
                self.assertEqual([n['version'] for n in news.earlier('1.1.0', 5)], ['1.0.4', '1.0.3', '1.0.2', '1.0.1'])
                self.assertEqual([n['version'] for n in news.earlier('1.0.4', 5)], ['1.0.3', '1.0.2', '1.0.1'])
                self.assertEqual([n['version'] for n in news.earlier('1.0.3', 5)], ['1.0.2', '1.0.1'])
                self.assertEqual([n['version'] for n in news.earlier('1.0.2', 5)], ['1.0.1'])
                self.assertFalse(news.hasEarlier('1.0.1'))

    def test_a_fresh_install(self):
        news = self.tree_news(self.config(platurum_terms_of_use_accepted=0), 'en_UK')
        self.assertEqual(self.stored(), ('1.4.16', None, None))
        self.assertEqual(news.lit, [])
        self.assertEqual([n['version'] for n in news.notes()], ['1.4.16'])


class TestTheTreesNotesLinter(_NewsBase):
    """linter (reads the tree's notes files as text): the sheet of 1.4.16 shows the lines of en.txt and ru_RU.txt of
    1.4.16 as they are written, without the "• " marker, in the file's order"""

    def test_the_sheet_shows_the_files(self):
        from electrum.gui.qml.qenews import QENews
        cfg = self.config(platurum_terms_of_use_accepted=1, platurum_news_seen={'whatsnew': '1.4.15'})
        d = os.path.join(ROOT, 'contrib', 'platurum', 'release-notes', '1.4.16')
        for lang, name in (('en_UK', 'en.txt'), ('ru_RU', 'ru_RU.txt')):
            with self.subTest(lang=lang):
                with open(os.path.join(d, name), encoding='utf-8') as f:
                    want = [line[len('• '):] for line in f.read().split('\n') if line]
                news = QENews(cfg, debug_build=False, language=lang)
                self.assertEqual(news.notes(), [{'version': '1.4.16', 'items': want}])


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
