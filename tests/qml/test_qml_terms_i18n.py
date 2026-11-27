"""Platurum, track terms-i18n (BR-64): the Terms of Use in the phone's language, with a note that the translation is for
convenience and the English text applies; English, and a language without the translation, show the English text alone.

Where the expected values come from. From outside the code: the English text is
tests/test_platurum_defaults.TERMS_TEXT (the hand-written literal of BR-16); the names are the brief's list
(acceptance 3); the English note and the list of languages are written by hand in this file (the brief gives the
note's meaning, and the directory and the count of the languages); the direction a text reads in comes from
Python's unicodedata (a second implementation of the Unicode bidi classes, not Qt's). NOT from outside: NOTE_RU and
TERMS_RU are the catalog's own Russian text pinned as of 773311011 (paragraph 1: as of track app-texts, the publisher
Perlover Traffic s.r.o.) — a regression trap that turns red on any change of the Russian text, not a proof of its
meaning; the Russian meaning rests on
contrib/platurum/locale/money-review/ru_RU.tsv (blind back translation and judge) and the coordinator's reading. The
catalog is the committed contrib/platurum/locale/po compiled by the shipped compiler
(i18n_tool.compile_po) into a temporary directory, Electrum's catalog left empty, the language set by
electrum.i18n.set_language as run_electrum does — all in a subprocess, so the language of this test process stays
English.

Behaviour:
- TestTermsInEveryLanguage: every language of the catalog (the language files of contrib/platurum/locale/po) gives the
  whole translation — the note and three numbered paragraphs, none equal to the English — with the names as written;
  in every language the note and the terms text start in the direction the language's script reads in (their first
  strong character: it sets the base direction of the whole text, all paragraphs, in a QML Text; a right-to-left
  text that starts with a Latin name is laid out left to right — review finding P1); English gives None; Russian
  gives the pinned Russian text; a catalog that lacks any one part — the note or one paragraph — gives None (the
  English text alone, never half translated; the state is produced for each part and checked to be that part alone
  missing); the QML wizard's three properties follow the language set AT THE READ, not at import; the desktop's
  constant stays English with Russian set before messages.py is executed.
- TestTermsPage: the real WCTermsOfUseRequest.qml with the real QETermsOfUseWizard, in a phone-width window at the
  largest text (the phone's font 2.0 times "Text size" 150 %): in Russian the note is shown, then the translation, then
  the English text; in English neither the note nor the English card; in every language of the catalog the texts are
  inside the window, wrap instead of running out, do not overlap, and the page scrolls to its last line; every text
  below the heading is aligned by Qt to the side its script reads from (effectiveHorizontalAlignment: the rendering
  side of P1). The cell prints the page height per language (the longest one is the language of the emulator
  screenshots).
"""
import json
import os
import subprocess
import sys
import tempfile
import unicodedata
import unittest

from ..test_platurum_defaults import TERMS_TEXT

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
M3 = os.path.join(ROOT, 'electrum', 'gui', 'qml', 'components_m3')
PO_DIR = os.path.join(ROOT, 'contrib', 'platurum', 'locale', 'po')

# the brief: «the same for EVERY language of the catalog (contrib/platurum/locale/po/*.po, 34)»
CATALOG_LANGUAGES = ['ar_SA', 'bg_BG', 'cs_CZ', 'da_DK', 'de_DE', 'el_GR', 'eo_UY', 'es_ES', 'fa_IR', 'fr_FR', 'hu_HU',
                     'hy_AM', 'id_ID', 'it_IT', 'ja_JP', 'ky_KG', 'lv_LV', 'nb_NO', 'nl_NL', 'pl_PL', 'pt_BR', 'pt_PT',
                     'ro_RO', 'ru_RU', 'sk_SK', 'sl_SI', 'sv_SE', 'ta_IN', 'th_TH', 'tr_TR', 'uk_UA', 'vi_VN', 'zh_CN',
                     'zh_TW']
# the brief, acceptance 3: names stay as written in every language
NAMES_OF_PARAGRAPH_1 = ['Platurum', 'Electrum', 'MIT', 'Perlover Traffic s.r.o.']
NOTE_EN = ('This is a translation for convenience. If it differs from the English text shown below, the English text '
           'applies.')
# the four parts of the terms the all-or-nothing rule covers, in English (the catalog keys): the note and the paragraphs
PARTS = [['note', NOTE_EN]] + [[f'paragraph {i}', p] for i, p in enumerate(TERMS_TEXT.split('\n\n'), 1)]
# the catalog's Russian text pinned as of 773311011 (paragraph 1 as of app-texts): a regression trap, not a proof of
# the meaning (see the docblock)
NOTE_RU = 'Это перевод для удобства. Если он расходится с английским текстом ниже, действует английский текст.'
TERMS_RU = (
    '1. Platurum распространяется компанией Perlover Traffic s.r.o. по лицензии MIT. Он основан на Electrum. '
    'Прежде всего это означает, что программа Platurum предоставляется «как есть» и без гарантии.'
    '\n\n'
    '2. Мы не банк и не поставщик финансовых услуг. Кроме того, мы не храним данные учётных записей пользователей и не '
    'являемся посредником во взаимодействии нашей программы с блокчейном Bitcoin. Поэтому у нас нет возможности '
    'заморозить средства или отменить мошенническую транзакцию.'
    '\n\n'
    '3. Мы не оказываем пользователям частную поддержку. Все проблемы решаются публично. Если кто-то, выдающий себя за '
    '«поддержку Platurum», предлагает помочь вам по частному каналу связи, то, скорее всего, это мошенник, который '
    'пытается украсть ваши биткоины.'
)

# the scene of the page (brief acceptance 5): 360 dp wide, the phone's font 2.0, "Text size" 150 %
WIDTH, HEIGHT, SYSTEM_FONT, TEXT_SIZE = 360, 640, 2.0, 150
# Qt.AlignLeft and Qt.AlignRight (the values of Qt's enum, written by hand)
ALIGN_LEFT, ALIGN_RIGHT = 1, 2
LTR, RTL = 'left-to-right', 'right-to-left'


def _bidi_strong(text):
    """the bidi classes of the strong characters of the text, in order (L; R and AL: Hebrew, Arabic, Persian)"""
    return [b for b in map(unicodedata.bidirectional, text) if b in ('L', 'R', 'AL')]


def _first_strong(text):
    return next((c for c in text if unicodedata.bidirectional(c) in ('L', 'R', 'AL')), '')


def _base_direction(text):
    """the direction of the first strong character: it sets the base direction of a plain text — of all of it, its
    paragraphs included, in a QML Text (Qt's natural alignment follows it)"""
    first = _first_strong(text)
    return RTL if first and unicodedata.bidirectional(first) != 'L' else LTR


def _script_direction(text):
    """the direction most strong characters of the text read in, i.e. the language's script: the Latin names inside a
    Persian or Arabic text are the minority"""
    strong = _bidi_strong(text)
    rtl = sum(b != 'L' for b in strong)
    return RTL if rtl > len(strong) - rtl else LTR

_COMMON = r'''
import importlib.util, json, os, sys, tempfile
sys.path.insert(0, os.getcwd())
from electrum import i18n
spec = importlib.util.spec_from_file_location('tool', os.path.join('contrib', 'platurum', 'locale', 'i18n_tool.py'))
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)
args = json.loads(sys.argv[1])
tmp = tempfile.mkdtemp(prefix='terms-')
fork, empty = os.path.join(tmp, 'fork'), os.path.join(tmp, 'empty')
os.makedirs(empty)
for name in sorted(os.listdir(os.path.join('contrib', 'platurum', 'locale', 'po'))):
    if name.endswith('.po'):
        tool.compile_po(os.path.join('contrib', 'platurum', 'locale', 'po', name),
                        os.path.join(fork, name[:-3], 'LC_MESSAGES', 'platurum.mo'))
i18n.FORK_LOCALE_DIR, i18n.LOCALE_DIR = fork, empty  # the shipped fork catalog alone
compiled = sorted(os.listdir(fork))

def wizard():
    from electrum.simple_config import SimpleConfig
    from electrum.gui.qml.qewizard import QETermsOfUseWizard
    import types
    config = SimpleConfig({'electrum_path': os.path.join(tmp, 'electrum')})
    return QETermsOfUseWizard(types.SimpleNamespace(daemon=types.SimpleNamespace(config=config)))
'''

_CATALOG_SCRIPT = _COMMON + r'''
from PyQt6.QtCore import QCoreApplication
app = QCoreApplication(sys.argv[:1])
from electrum.gui import messages
out = {'compiled': compiled, 'langs': {}}
for lang in compiled:
    i18n.set_language(lang)
    out['langs'][lang] = messages.terms_of_use_translation()
i18n.set_language('en_UK')
out['en'] = messages.terms_of_use_translation()

# the language set at the read: one wizard object, the language changed under it
w = wizard()
reads = []
for lang in ('en_UK', 'ru_RU', 'en_UK'):
    i18n.set_language(lang)
    reads.append([lang, w.termsOfUseText, w.termsOfUseNote, w.termsOfUseOriginal])
out['reads'] = reads

# the desktop's constant, with Russian set BEFORE messages.py is executed (a fresh module object from the same file)
i18n.set_language('ru_RU')
spec2 = importlib.util.spec_from_file_location('messages_under_ru', messages.__file__)
m2 = importlib.util.module_from_spec(spec2)
spec2.loader.exec_module(m2)
out['desktop_under_ru'] = m2.MSG_TERMS_OF_USE

# a catalog that lacks one part — the Russian file without the note, or without one paragraph — one catalog per part,
# each compiled into its own directory; the parts (their English keys) come from the cell, never from messages.py;
# 'translated' tells, part by part, whether the real loader translates it in that catalog (the state, checked)
src = open(os.path.join('contrib', 'platurum', 'locale', 'po', 'ru_RU.po'), encoding='utf-8').read()
out['partial'] = {}
for name, english in args['parts']:
    start = src.index('msgid "' + english[:40])
    end = src.index('\n\n', start)
    cut = os.path.join(tmp, 'without-' + name.replace(' ', '-') + '.po')
    open(cut, 'w', encoding='utf-8').write(src[:start] + src[end + 2:])
    cut_dir = os.path.join(tmp, 'without-' + name.replace(' ', '-'))
    tool.compile_po(cut, os.path.join(cut_dir, 'ru_RU', 'LC_MESSAGES', 'platurum.mo'))
    i18n.FORK_LOCALE_DIR = cut_dir
    i18n.set_language('ru_RU')
    out['partial'][name] = {'translated': [i18n._(e) != e for _n, e in args['parts']],
                            'terms': messages.terms_of_use_translation(),
                            'wizard': [w.termsOfUseText, w.termsOfUseNote, w.termsOfUseOriginal]}
print('JSON ' + json.dumps(out, ensure_ascii=False))
sys.stdout.flush()
os._exit(0)
'''

_PAGE_SCRIPT = _COMMON + r'''
import time
from PyQt6.QtCore import QObject, QUrl, QEventLoop, pyqtProperty, pyqtSignal, pyqtSlot
from PyQt6.QtGui import QGuiApplication, QFont
from PyQt6.QtQml import QQmlComponent, QQmlEngine, qmlRegisterType

class Dummy(QObject):  # the themes import org.electrum
    pass

class Config(QObject):
    m3TextScaleChanged = pyqtSignal()
    @pyqtProperty(str, constant=True)
    def m3Theme(self): return 'light'
    @pyqtProperty(int, notify=m3TextScaleChanged)
    def m3TextScale(self): return args['setting']

class AppController(QObject):
    @pyqtSlot(result=float)
    def systemFontScale(self): return args['system']
    @pyqtSlot(result=bool)
    def isAndroid(self): return False
    @pyqtSlot(result=bool)
    def enforcesEdgeToEdge(self): return False

class Wizard(QObject):  # what WizardComponent.checkIsLast reads: wizard.wiz
    def __init__(self, wiz):
        super().__init__()
        self._wiz = wiz
    @pyqtProperty(QObject, constant=True)
    def wiz(self): return self._wiz

app = QGuiApplication(sys.argv[:1])
app.setFont(QFont('Roboto'))  # as on Android
qmlRegisterType(Dummy, 'org.electrum', 1, 0, 'Dummy')
m3dir = args['m3']
wiz = wizard()
wiz.startWizard()
engine = QQmlEngine()
ctx = engine.rootContext()
config, appcontroller, holder = Config(), AppController(), Wizard(wiz)
ctx.setContextProperty('Config', config)
ctx.setContextProperty('AppController', appcontroller)
ctx.setContextProperty('wiz', wiz)
ctx.setContextProperty('wizard', holder)
qml = ('import QtQuick\nimport QtQuick.Window\nimport QtQuick.Controls\nimport "%s"\nimport "%s"\nimport "%s"\n'
       % (QUrl.fromLocalFile(m3dir).toString(), QUrl.fromLocalFile(os.path.join(m3dir, 'controls')).toString(),
          QUrl.fromLocalFile(os.path.join(m3dir, 'wizard')).toString()) + r"""
Window {
    width: %d
    height: %d
    visible: true
    color: 'white'
    property QtObject m3: M3Theme {}
    WCTermsOfUseRequest { id: page; anchors.fill: parent }
    Item { id: twins; visible: false }  // outside the page: a twin never takes part in the page's layout

    function flickOf(item) {
        if (!item) return null
        if (item.contentHeight !== undefined && item.contentY !== undefined && item.flickableDirection !== undefined)
            return item
        for (var i = 0; i < item.children.length; i++) {
            var f = flickOf(item.children[i])
            if (f) return f
        }
        if (item.contentItem && item.contentItem !== item) return flickOf(item.contentItem)
        return null
    }
    function texts(item, acc) {
        if (!item || item.visible === false) return acc
        if (item.text !== undefined && item.font !== undefined && item.contentWidth !== undefined && item.text !== ''
                && item.lineCount !== undefined)
            acc.push(item)
        for (var i = 0; i < item.children.length; i++) texts(item.children[i], acc)
        if (item.contentItem && item.contentItem !== item && item.children.indexOf(item.contentItem) < 0)
            texts(item.contentItem, acc)
        return acc
    }
    function infoShown(item) {
        // the note's container: an M3InfoText (it has iconStyle) that is visible
        if (!item || item.visible === false) return false
        if (item.iconStyle !== undefined && item.tone !== undefined) return true
        for (var i = 0; i < item.children.length; i++) if (infoShown(item.children[i])) return true
        if (item.contentItem && item.contentItem !== item) return infoShown(item.contentItem)
        return false
    }
    function widestLine(t) {
        // the natural width of the widest line Qt lays out for the text t: a twin Text (hidden, outside the page) with
        // t's font, width, wrapping, line height, format and text, its lines read from lineLaidOut. Unlike
        // t.contentWidth it does not depend on the alignment: for a right-aligned (right-to-left) text Qt's
        // contentWidth also counts the blank advance after a line (review P1, fix round 1)
        var twin = Qt.createQmlObject('import QtQuick; Text { property real widest: 0; '
            + 'onLineLaidOut: (line) => { widest = Math.max(widest, line.implicitWidth) } }', twins)
        twin.font = t.font
        twin.wrapMode = t.wrapMode
        twin.lineHeightMode = t.lineHeightMode
        twin.lineHeight = t.lineHeight
        twin.textFormat = t.textFormat
        twin.width = t.width
        twin.text = t.text
        var lines = twin.lineCount
        var widest = twin.widest
        twin.destroy()
        return lines > 0 ? widest : -1
    }
    function measure() {
        var flick = flickOf(page)
        var list = texts(flick.contentItem, [])
        var out = []
        for (var i = 0; i < list.length; i++) {
            var t = list[i]
            var p = t.mapToItem(flick.contentItem, 0, 0)
            var w = t.mapToItem(null, 0, 0)
            out.push({ text: t.text, x: w.x, width: t.width, contentWidth: t.contentWidth, y: p.y,
                       height: t.height, contentHeight: t.contentHeight, truncated: t.truncated === true,
                       wrap: t.wrapMode, align: t.effectiveHorizontalAlignment, widestLine: widestLine(t) })
        }
        var before = flick.contentY
        flick.contentY = Math.max(0, flick.contentHeight - flick.height)
        var end = flick.contentY
        flick.contentY = before
        return JSON.stringify({ textScale: m3.textScale, flickHeight: flick.height,
                                contentHeight: flick.contentHeight, interactive: flick.interactive,
                                endY: end, note: infoShown(flick.contentItem), texts: out })
    }
}
""" % (args['width'], args['height']))
c = QQmlComponent(engine)
c.setData(qml.encode(), QUrl.fromLocalFile(os.path.join(m3dir, 'scene.qml')))
w = c.create()
if w is None:
    print('JSON ' + json.dumps({'error': c.errorString()}))
    sys.stdout.flush()
    os._exit(0)

def settle():
    t0 = time.monotonic()
    while time.monotonic() - t0 < 0.3:
        app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 10)
        time.sleep(0.005)

out = {'compiled': compiled, 'langs': {}}
for lang in args['langs']:
    i18n.set_language(lang)
    wiz.termsOfUseChanged.emit()
    settle()
    out['langs'][lang] = json.loads(w.measure())
print('JSON ' + json.dumps(out, ensure_ascii=False))
sys.stdout.flush()
os._exit(0)
'''


def _run(script, args):
    env = dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material')
    proc = subprocess.run([sys.executable, '-c', script, json.dumps(args)], cwd=ROOT, env=env, capture_output=True,
                          text=True, timeout=600)
    lines = [ln for ln in proc.stdout.splitlines() if ln.startswith('JSON ')]
    if not lines:
        raise AssertionError(f'no result (exit {proc.returncode}):\n{proc.stdout[-3000:]}\n{proc.stderr[-3000:]}')
    out = json.loads(lines[-1][5:])
    if 'error' in out:
        raise AssertionError(out['error'])
    return out


class TestTermsInEveryLanguage(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.out = _run(_CATALOG_SCRIPT, {'parts': PARTS})

    def test_the_catalog_has_the_languages_of_the_brief(self):
        self.assertEqual(CATALOG_LANGUAGES, self.out['compiled'])
        self.assertEqual(CATALOG_LANGUAGES, sorted(n[:-3] for n in os.listdir(PO_DIR) if n.endswith('.po')))

    def test_every_language_shows_the_whole_translation_with_the_note(self):
        english = TERMS_TEXT.split('\n\n')
        for lang in CATALOG_LANGUAGES:
            with self.subTest(lang=lang):
                got = self.out['langs'][lang]
                if got is None:
                    raise AssertionError(f'{lang}: no translation of the terms')
                note, terms = got
                paragraphs = terms.split('\n\n')
                self.assertEqual(3, len(paragraphs))
                self.assertNotEqual(NOTE_EN, note)
                self.assertNotEqual('', note.strip())
                for i, (p, e) in enumerate(zip(paragraphs, english), 1):
                    self.assertTrue(p.startswith(f'{i}. '), p)
                    self.assertNotEqual(e, p)
                for name in NAMES_OF_PARAGRAPH_1:
                    self.assertIn(name, paragraphs[0])
                self.assertIn('Platurum', paragraphs[2])  # the impostor's label keeps the name

    def test_every_language_starts_the_note_and_the_terms_in_the_direction_of_its_script(self):
        # review P1: the first strong character sets the base direction of the whole terms text on the page; a
        # Persian text that starts with «Platurum» is laid out left to right, its Latin names in the wrong order
        for lang in CATALOG_LANGUAGES:
            with self.subTest(lang=lang):
                got = self.out['langs'][lang]
                self.assertIsNotNone(got, f'{lang}: no translation of the terms')
                note, terms = got
                script = _script_direction(note + terms)
                self.assertEqual([script, script], [_base_direction(note), _base_direction(terms)],
                                 f'{lang}: the script reads {script}; the note starts with {_first_strong(note)!r}, '
                                 f'the terms with {_first_strong(terms)!r}: {terms[:30]!r}')

    def test_english_shows_no_translation(self):
        self.assertIsNone(self.out['en'])

    def test_russian_is_the_russian_text(self):
        self.assertEqual([NOTE_RU, TERMS_RU], self.out['langs']['ru_RU'])

    def test_the_wizard_follows_the_language_at_the_read(self):
        self.assertEqual([['en_UK', TERMS_TEXT, '', ''],
                          ['ru_RU', TERMS_RU, NOTE_RU, TERMS_TEXT],
                          ['en_UK', TERMS_TEXT, '', '']], self.out['reads'])

    def test_a_catalog_without_any_one_part_shows_the_english_text_alone(self):
        names = [name for name, _english in PARTS]
        for name in names:
            with self.subTest(part=name):
                got = self.out['partial'][name]
                # the state produced is the one meant: that part alone untranslated, the other three translated
                self.assertEqual([n != name for n in names], got['translated'])
                self.assertIsNone(got['terms'])
                self.assertEqual([TERMS_TEXT, '', ''], got['wizard'])

    def test_the_desktop_constant_stays_english(self):
        self.assertEqual(TERMS_TEXT, self.out['desktop_under_ru'])


class TestTermsPage(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.out = _run(_PAGE_SCRIPT, {'m3': M3, 'width': WIDTH, 'height': HEIGHT, 'system': SYSTEM_FONT,
                                      'setting': TEXT_SIZE, 'langs': ['en_UK'] + CATALOG_LANGUAGES})
        heights = sorted(((v['contentHeight'], k) for k, v in cls.out['langs'].items()), reverse=True)
        print(f'\nterms page {WIDTH}x{HEIGHT} at {SYSTEM_FONT} x {TEXT_SIZE} %: content height per language '
              f'(highest first): ' + ', '.join(f'{k} {h:.0f}' for h, k in heights))

    def test_the_scale_is_the_largest(self):
        self.assertEqual(3.0, self.out['langs']['ru_RU']['textScale'])

    def test_russian_shows_the_note_the_translation_and_the_english_text_in_this_order(self):
        page = self.out['langs']['ru_RU']
        self.assertTrue(page['note'])
        shown = [t['text'] for t in sorted(page['texts'], key=lambda t: t['y'])]
        # (the heading is the first text: qsTranslate, Electrum's catalog — not installed in this scene, not this track's)
        self.assertEqual([NOTE_RU, TERMS_RU, 'English', TERMS_TEXT], shown[1:])

    def test_english_shows_the_english_text_alone(self):
        page = self.out['langs']['en_UK']
        self.assertFalse(page['note'])
        shown = [t['text'] for t in sorted(page['texts'], key=lambda t: t['y'])]
        self.assertEqual([TERMS_TEXT], shown[1:])

    def test_every_text_is_aligned_to_the_side_its_script_reads_from(self):
        # review P1 as Qt renders it: no text of the page sets its alignment, so Qt aligns each by its first strong
        # character; a right-to-left text must come out right-aligned, a left-to-right one left-aligned
        for lang, page in self.out['langs'].items():
            with self.subTest(lang=lang):
                shown = sorted(page['texts'], key=lambda t: t['y'])[1:]  # the heading is centred on purpose
                self.assertGreater(len(shown), 0)
                for t in shown:
                    want = ALIGN_RIGHT if _script_direction(t['text']) == RTL else ALIGN_LEFT
                    self.assertEqual(want, t['align'], f'{lang}: {t["text"][:40]!r}')

    def test_every_language_fits_the_width_wraps_and_scrolls(self):
        for lang, page in self.out['langs'].items():
            with self.subTest(lang=lang):
                self.assertGreater(len(page['texts']), 1)
                for t in page['texts']:
                    self.assertFalse(t['truncated'], t['text'][:40])
                    self.assertGreaterEqual(t['x'], 0, t['text'][:40])
                    self.assertLessEqual(t['x'] + t['width'], WIDTH, t['text'][:40])
                    # the widest line, not contentWidth: see widestLine (review P1, fix round 1)
                    self.assertGreater(t['widestLine'], 0, t['text'][:40])
                    self.assertLessEqual(t['widestLine'], t['width'] + 1, t['text'][:40])
                    self.assertLessEqual(t['contentHeight'], t['height'] + 1, t['text'][:40])
                shown = sorted(page['texts'], key=lambda t: t['y'])
                for a, b in zip(shown, shown[1:]):
                    self.assertLessEqual(a['y'] + a['height'], b['y'] + 0.5, (a['text'][:30], b['text'][:30]))
                # the text is taller than the page at this size: it scrolls, and to its last line
                self.assertGreater(page['contentHeight'], page['flickHeight'])
                self.assertTrue(page['interactive'])
                last = shown[-1]
                self.assertLessEqual(last['y'] + last['height'], page['endY'] + page['flickHeight'])


if __name__ == '__main__':
    unittest.main()
