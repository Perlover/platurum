"""Platurum, track play-listings (BR-365): the check of the Google Play store-listing texts
(contrib/platurum/play-listing/check.py) and the tree's own texts.

Expected values are literals written here by hand from the brief of the track (items 2, 3 and 5): the limits of title,
short and full description in Unicode code points, the refusal lines, the language list; never read from check.py.

Behaviour (the real check.py, its functions and its command line, on temporary trees made here):
- TestTheRules: a tree with its own contrib/platurum/release/play-upload.py (a PLAY_LANG of en, de_DE, fa_IR, ja_JP and
  eo_UY without a Play language) and good texts passes; each rule of the docstring is refused alone, with its exact line: a
  missing language, a directory of a catalogue Play does not offer or the table does not name, an extra or a missing
  file, the limits at the limit and one above (counted in code points, not bytes), a line end after the last line, a
  byte order mark, a CR, a space at the start or at a line end, text not in NFC, an empty file, a title on two lines, a
  space after full-width punctuation in ja_JP only, an
  invisible character by code point (U+200C allowed in fa_IR only), markup, an emoji, a link other than platurum.app,
  a title without Platurum, a full description without the publisher or not ending with the website.
- TestTheTable: the language list is the table of play-upload.py: a row added there makes its language missing here.

Linters (they read the product's texts, not its behaviour):
- TestTheTree (linter): the tree's own texts pass the check, in exactly the languages of the brief; en is the approved
  text (listing-v3 section 3) and ru_RU the approved section 4 with five terms replaced by the app catalogue's (ончейн
  three times, провайдер обмена twice, совместное закрытие; the coordinator's decision, the owner is told) — their sha256
  computed by a script from the approved files with exactly those replacements, never from the tree's files.
"""
import hashlib
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHECK_PY = os.path.join(ROOT, 'contrib', 'platurum', 'play-listing', 'check.py')

_spec = importlib.util.spec_from_file_location('play_listing_check', CHECK_PY)
check = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(check)

SITE = 'https://platurum.app'
GOOD_FULL = 'Platurum is a wallet.\n\n• One.\n• Two.\n\nDeveloped and published by Perlover Traffic s.r.o.\nWebsite: ' + SITE
TABLE = "PLAY_LANG = {\n    'en': 'en-US', 'de_DE': 'de-DE', 'fa_IR': 'fa-IR', 'ja_JP': 'ja-JP', 'eo_UY': None,\n}\n"


class _Tree(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix='play-listing-test.')
        self.addCleanup(shutil.rmtree, self.root)
        rel = os.path.join(self.root, 'contrib', 'platurum', 'release')
        os.makedirs(rel)
        with open(os.path.join(rel, 'play-upload.py'), 'w', encoding='utf-8') as f:
            f.write('#!/usr/bin/env python3\nimport os\n' + TABLE + "TRACK = 'internal'\n")
        self.base = os.path.join(self.root, 'contrib', 'platurum', 'play-listing')
        os.makedirs(self.base)
        for lang in ('en', 'de_DE', 'fa_IR', 'ja_JP'):
            self.put(lang, 'title.txt', 'Platurum: Bitcoin & Lightning')
            self.put(lang, 'short-description.txt', 'Keys stay on your phone.')
            self.put(lang, 'full-description.txt', GOOD_FULL)

    def put(self, lang, name, text, raw=None):
        d = os.path.join(self.base, lang)
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, name), 'wb') as f:
            f.write(raw if raw is not None else text.encode('utf-8'))

    def run_check(self):
        return check.check(self.root)


class TestTheRules(_Tree):
    """behaviour: check.check() on a tree made here"""

    def test_a_good_tree(self):
        self.assertEqual(self.run_check(), [])
        r = subprocess.run([sys.executable, '-I', CHECK_PY, '--root', self.root], capture_output=True, text=True, timeout=60)
        self.assertEqual((r.returncode, r.stdout), (0, 'play listing: ok\n'))

    def test_the_command_line_refuses_with_exit_1(self):
        shutil.rmtree(os.path.join(self.base, 'de_DE'))
        r = subprocess.run([sys.executable, '-I', CHECK_PY, '--root', self.root], capture_output=True, text=True, timeout=60)
        self.assertEqual((r.returncode, r.stdout), (1, 'refused: play listing: missing de_DE\n'))

    def test_languages(self):
        shutil.rmtree(os.path.join(self.base, 'de_DE'))
        shutil.rmtree(os.path.join(self.base, 'fa_IR'))
        self.assertEqual(self.run_check(), ['refused: play listing: missing de_DE, fa_IR'])
        self.setUp()
        self.put('eo_UY', 'title.txt', 'Platurum')
        self.assertEqual(self.run_check(), ['refused: play listing: eo_UY: Play offers no such language'])
        self.setUp()
        self.put('kk_KZ', 'title.txt', 'Platurum')
        self.assertEqual(self.run_check(),
                         ['refused: play listing: kk_KZ: no row in the table of Play languages (play-upload.py PLAY_LANG)'])
        self.setUp()
        with open(os.path.join(self.base, 'notes.txt'), 'w') as f:
            f.write('x')
        self.assertEqual(self.run_check(), ['refused: play listing: notes.txt: not a language directory'])

    def test_files(self):
        self.put('de_DE', 'video.txt', 'x')
        os.remove(os.path.join(self.base, 'en', 'short-description.txt'))
        self.assertEqual(self.run_check(), [
            'refused: play listing: de_DE: video.txt: not one of the three field files',
            'refused: play listing: en: missing short-description.txt'])

    def test_limits_in_code_points(self):
        # 30, 80 and 4000 characters pass; 31, 81 and 4001 are refused. Non-ASCII letters: code points, not bytes.
        title30 = 'Platurum ' + 'Ä' * 21
        short80 = 'Ж' * 80
        tail = '\n\nDeveloped and published by Perlover Traffic s.r.o.\nWebsite: ' + SITE
        full4000 = '日' * (4000 - len(tail)) + tail
        self.assertEqual((len(title30), len(short80), len(full4000)), (30, 80, 4000))
        self.put('de_DE', 'title.txt', title30)
        self.put('de_DE', 'short-description.txt', short80)
        self.put('de_DE', 'full-description.txt', full4000)
        self.assertEqual(self.run_check(), [])
        self.put('de_DE', 'title.txt', title30 + 'Ä')
        self.put('de_DE', 'short-description.txt', short80 + 'Ж')
        self.put('de_DE', 'full-description.txt', '日' + full4000)
        self.assertEqual(self.run_check(), [
            'refused: play listing: de_DE: title.txt: 31 characters (30 at most)',
            'refused: play listing: de_DE: short-description.txt: 81 characters (80 at most)',
            'refused: play listing: de_DE: full-description.txt: 4001 characters (4000 at most)'])

    def test_the_shape_of_a_file(self):
        cases = [
            ('short-description.txt', 'Keys stay on your phone.\n'.encode(), 'a line end after the last line'),
            ('short-description.txt', '\ufeffKeys.'.encode('utf-8'), 'a byte order mark'),
            ('full-description.txt', GOOD_FULL.replace('\n', '\r\n').encode(), 'a CR line end (LF only)'),
            ('short-description.txt', b' Keys.', 'a space at its start or end'),
            ('short-description.txt', b'', 'empty'),
            ('title.txt', b'Platurum:\nBitcoin', 'more than one line'),
            ('short-description.txt', b'\xff\xfe', 'not UTF-8'),
            ('full-description.txt', GOOD_FULL.replace('• One.', '• One. ').encode(), 'a space at the end of a line'),
            ('short-description.txt', 'Café keys.'.encode('utf-8'), 'not in Unicode NFC form'),
        ]
        for name, raw, want in cases:
            with self.subTest(want=want):
                self.setUp()
                self.put('en', name, None, raw=raw)
                self.assertEqual(self.run_check(), ['refused: play listing: en: %s: %s' % (name, want)])

    def test_cjk_no_space_after_full_width_punctuation(self):
        # round 1 (review A F3): ja_JP, zh_CN, zh_TW join sentences without a space; the same text elsewhere is fine
        spaced = GOOD_FULL.replace('Platurum is a wallet.', '\u9322\u5305\u3002 \u8d70\u5427\uff1f Platurum.')
        self.put('ja_JP', 'full-description.txt', spaced)
        self.put('de_DE', 'full-description.txt', spaced)
        self.assertEqual(self.run_check(),
                         ['refused: play listing: ja_JP: full-description.txt: a space after full-width punctuation'])
        self.put('ja_JP', 'full-description.txt', spaced.replace('\u3002 ', '\u3002').replace('\uff1f ', '\uff1f'))
        self.assertEqual(self.run_check(), [])

    def test_invisible_characters_by_code_point(self):
        for ch, code in (('\u202e', 'U+202E'), ('\u200f', 'U+200F'), ('\u200e', 'U+200E'), ('\u2066', 'U+2066'),
                         ('\u200b', 'U+200B'), ('\u00ad', 'U+00AD'), ('\t', 'U+0009'), ('\u2028', 'U+2028'),
                         ('\u200c', 'U+200C'), ('\u200d', 'U+200D')):
            with self.subTest(code=code):
                self.setUp()
                self.put('de_DE', 'full-description.txt', GOOD_FULL.replace('One', 'O' + ch + 'ne'))
                self.assertEqual(self.run_check(),
                                 ['refused: play listing: de_DE: full-description.txt: an invisible character ' + code])
        # U+200C ZERO WIDTH NON-JOINER is Persian spelling: allowed in fa_IR, in every field
        self.setUp()
        self.put('fa_IR', 'full-description.txt', GOOD_FULL.replace('One', 'O\u200cne'))
        self.put('fa_IR', 'short-description.txt', 'می\u200cشود')
        self.assertEqual(self.run_check(), [])
        # but no other invisible character there
        self.put('fa_IR', 'short-description.txt', 'می\u200fشود')
        self.assertEqual(self.run_check(),
                         ['refused: play listing: fa_IR: short-description.txt: an invisible character U+200F'])
        # a line end is allowed in the full description only
        self.setUp()
        self.put('de_DE', 'short-description.txt', 'Keys.\nNo account.')
        self.assertEqual(self.run_check(), ['refused: play listing: de_DE: short-description.txt: more than one line'])

    def test_markup_emoji_and_links(self):
        cases = [
            ('Keys <b>here</b>.', 'markup'),
            ('Keys **here**.', 'markup'),
            ('Keys [here](x).', 'markup'),
            ('Keys `here`.', 'markup'),
            ('Keys here \U0001F642', 'an emoji'),
            ('Keys at https://example.com now', "a link other than platurum.app: 'https://example.com'"),
            ('Keys at example.org now', "a link other than platurum.app: 'example.org'"),
            ('Keys at www.platurum.app now', "a link other than platurum.app: 'www.platurum.app'"),
        ]
        for text, want in cases:
            with self.subTest(text=text):
                self.setUp()
                self.put('en', 'short-description.txt', text)
                self.assertEqual(self.run_check(), ['refused: play listing: en: short-description.txt: ' + want])
        # the site itself is allowed, bare and in full, also before a full stop
        self.setUp()
        self.put('en', 'short-description.txt', 'See platurum.app. Or https://platurum.app.')
        self.assertEqual(self.run_check(), [])

    def test_required_words(self):
        self.put('de_DE', 'title.txt', 'Bitcoin & Lightning')
        self.put('en', 'full-description.txt', GOOD_FULL.replace('Perlover Traffic s.r.o.', 'someone'))
        self.put('fa_IR', 'full-description.txt', GOOD_FULL + '.')
        self.assertEqual(self.run_check(), [
            'refused: play listing: de_DE: title.txt: no Platurum',
            'refused: play listing: en: full-description.txt: no "Perlover Traffic s.r.o."',
            'refused: play listing: fa_IR: full-description.txt: does not end with https://platurum.app'])


class TestTheTable(_Tree):
    """behaviour: the languages come from PLAY_LANG of the tree's play-upload.py (the one table)"""

    def test_a_row_added_there_is_missing_here(self):
        p = os.path.join(self.root, 'contrib', 'platurum', 'release', 'play-upload.py')
        with open(p, encoding='utf-8') as f:
            src = f.read()
        with open(p, 'w', encoding='utf-8') as f:
            f.write(src.replace("'eo_UY': None,", "'eo_UY': None, 'fr_FR': 'fr-FR', 'kk_KZ': None,"))
        self.assertEqual(self.run_check(), ['refused: play listing: missing fr_FR'])
        os.remove(p)
        self.assertEqual(self.run_check(),
                         ['refused: play listing: cannot read PLAY_LANG of contrib/platurum/release/play-upload.py'])


class TestTheTree(unittest.TestCase):
    """linter: the tree's own texts (they are read as text; this is not behaviour)"""

    def test_the_tree_passes(self):
        r = subprocess.run([sys.executable, '-I', CHECK_PY], capture_output=True, text=True, timeout=60)
        self.assertEqual((r.returncode, r.stdout), (0, 'play listing: ok\n'))

    def test_the_languages(self):
        # brief item 2: en and every catalogue language Play offers (eo_UY has none), spelled here by hand
        want = ('en ar_SA bg_BG cs_CZ da_DK de_DE el_GR es_ES fa_IR fr_FR hu_HU hy_AM id_ID it_IT ja_JP ky_KG lv_LV '
                'nb_NO nl_NL pl_PL pt_BR pt_PT ro_RO ru_RU sk_SK sl_SI sv_SE ta_IN th_TH tr_TR uk_UA vi_VN zh_CN zh_TW')
        base = os.path.dirname(CHECK_PY)
        got = sorted(n for n in os.listdir(base) if os.path.isdir(os.path.join(base, n)) and n != '__pycache__')
        self.assertEqual(got, sorted(want.split()))
        for lang in got:
            self.assertEqual(sorted(os.listdir(os.path.join(base, lang))),
                             ['full-description.txt', 'short-description.txt', 'title.txt'], lang)

    def test_en_and_ru_are_the_approved_texts(self):
        # the approved texts of the brand notes (listing-v3 §2-§4), hashed by hand from the approved files
        want = {
            ('en', 'title.txt'): 'Platurum: Bitcoin & Lightning',
            ('en', 'short-description.txt'): 'Keys stay on your phone. No account. The wallet finds Lightning routes itself.',
            ('ru_RU', 'title.txt'): 'Platurum: Bitcoin и Lightning',
            ('ru_RU', 'short-description.txt'):
                'Ключи — на телефоне. Без учётной записи. Маршруты Lightning кошелёк ищет сам.',
        }
        base = os.path.dirname(CHECK_PY)
        for (lang, name), text in want.items():
            with open(os.path.join(base, lang, name), encoding='utf-8') as f:
                self.assertEqual(f.read(), text, (lang, name))
        sha = {}
        for lang in ('en', 'ru_RU'):
            with open(os.path.join(base, lang, 'full-description.txt'), 'rb') as f:
                sha[lang] = hashlib.sha256(f.read()).hexdigest()
        self.assertEqual(sha, {'en': EN_FULL_SHA256, 'ru_RU': RU_FULL_SHA256})


# sha256 of the approved full descriptions (listing-v3 §3 and §4, the code blocks' text without a final line end);
# ru_RU: §4 with the five catalogue terms of the second reader (ончейн ×3, провайдер обмена ×2 places, совместное
# закрытие) replaced in the approved block
EN_FULL_SHA256 = '85b362ce64e1a636c83be926b23cf55ddb8b8479b2f02aaaa8506c68196aea5a'
RU_FULL_SHA256 = '6301741a0fc469780193c47fdc517ca80d9134648e3af3a090c3e0b082967725'


if __name__ == '__main__':
    unittest.main()
