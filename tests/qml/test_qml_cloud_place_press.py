"""Platurum, BR-260 slice 2a (track cloud-place, fix round 1: review B F1, F3, F5, F10 — adopted from reviewer B's probe
`.apk-build/evidence/cloud-place/review-B/cells/test_review_b_cloud_press.py`): the four new controls of the three pages
PRESSED, the restore page driven through a REAL empty find into its after-find state, and every drawn text of these pages
checked WHOLE at 360 dp, text 150 %, in every language of LANGS.

Behaviour, over P13's scene machinery (tests/qml/test_qml_cloud_place.py: the REAL ChannelBackupSheet.qml,
ChannelBackupPage.qml and ChannelBackupRestorePage.qml; the sheet's and Settings' object is the scene's stand-in Backup that
logs the slot it is called with; the restore page's object is the REAL QEChannelBackupRestore over the scene's PlainCloud
behind the real router), with the app's translator over the shipped catalogue of the language:
- the Drive row of Settings and of the sheet, pressed: `addCloud` once each, the row stays unticked (acceptance 1, 2);
- «Find the backup in Google Drive», pressed: the consent (`connect`), then the folder (`list_backups`) (acceptance 4);
- after that empty find: the error line «There is no backup of this wallet in Google Drive.» and «Try another account»,
  between the Drive row and «Open a backup file»;
- «Try another account», pressed: `forget` once, then the consent and the folder again;
- no drawn text of Settings, of the sheet (modes empty / busy / noservices / ticked) or of the restore page (before and after
  the find) is CUT in any language of LANGS (BR-294: no «…», the layout gives the lines). A drawn text counts as CUT when
  Qt marks it `truncated`, when it reaches past the window, or when it ends in «…» and no text of that language's catalogue
  (nor OK_ELLIPSIS_EN) ends so: M3ListItem shortens a headline of more than one line itself and Qt does not mark it
  (as tests/qml/test_qml_channel_backup_fits.py). The catalogue is the oracle of «whole» here, not the code measured.
The presses are asserted in en_UK; the after-find state is asserted reached in every language (never an empty pass).
LANGS: en_UK and every contrib/platurum/locale/po/<lang>.po but NO_FONT, whose scripts the test image has no font for
(`fc-list :lang=…` empty: a measure there would be of placeholder boxes); ar_SA, fa_IR, hy_AM fall back to DejaVu, wider
than a phone's Noto. CLOUD_PLACE_LANGS (comma-separated) replaces LANGS for a diagnostic run.
Red under a break (review B, `.apk-build/evidence/cloud-place/review-B/out/`): the Drive rows wired to `addFile` and «Try
another account» to `findInCloud` → mut-mb4_wiring.log; the restore page calling `findInCloud` when it opens →
mut-mb2_auto_find.log; the cut check on the pages of the tip before fix round 1 → sweep.log and fix round 1's report.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor

from . import test_qml_cloud_place as cp

PO_DIR = os.path.join(cp.ROOT, 'contrib', 'platurum', 'locale', 'po')
NO_FONT = {'ta_IN', 'th_TH', 'ja_JP', 'zh_CN', 'zh_TW'}
_env_langs = os.environ.get('CLOUD_PLACE_LANGS', '')
LANGS = (tuple(_env_langs.split(',')) if _env_langs else
         ('en_UK',) + tuple(sorted(f[:-3] for f in os.listdir(PO_DIR) if f.endswith('.po') and f[:-3] not in NO_FONT)))
WORKERS = 6  # one scene process per language, this many at a time

_PRESS_QML = r'''
    function pressPageCloud() {
        var o = find(page, 'channelBackupPageCloudRow')
        if (!o || !o.visible || !o.enabled) return 'no row'
        o.toggle()
        o.toggled()
        return 'pressed checked=' + o.checked
    }
    function pressSheetCloud() {
        var component = Qt.createComponent(Qt.resolvedUrl('ChannelBackupSheet.qml'))
        _sheet = component.createObject(app, { backup: Daemon.currentWallet.channelBackup })
        _sheet.open()
        var o = find(_sheet.contentItem.parent, 'channelBackupCloudRow')
        var r = 'no row'
        if (o && o.visible && o.enabled) {
            o.toggle()
            o.toggled()
            r = 'pressed checked=' + o.checked
        }
        _sheet.closeNow()
        _sheet = null
        return r
    }
    function pressRestore(name) {
        var o = find(_restore, name)
        if (!o || !o.visible || !o.enabled) return 'no row'
        o.clicked()
        return 'pressed'
    }
    function restoreError() {
        var o = find(_restore, 'channelBackupRestoreError')
        return JSON.stringify(o ? { visible: o.visible, text: '' + o.text } : null)
    }
    function full(root) {
        var out = []
        function walk(item) {
            var kids = item.children || []
            for (var i = 0; i < kids.length; i++) {
                var c = kids[i]
                if (!c.visible || c.width <= 0 || c.height <= 0) continue
                var p = c.mapToItem(null, 0, 0)
                if (c.lineCount !== undefined && c.text !== undefined && ('' + c.text) !== '')
                    out.push({ text: '' + c.text, truncated: c.truncated === true,
                               outside: p.x < -0.5 || p.x + c.width > app.width + 0.5 })
                walk(c)
            }
        }
        walk(root)
        return out
    }
    function fullPage() { return JSON.stringify(full(page)) }
    function openSheetForMeasure() {
        var component = Qt.createComponent(Qt.resolvedUrl('ChannelBackupSheet.qml'))
        _sheet = component.createObject(app, { backup: Daemon.currentWallet.channelBackup })
        _sheet.open()
    }
    function fullSheetAndClose() {
        var r = full(_sheet.contentItem.parent)
        _sheet.closeNow()
        _sheet = null
        return JSON.stringify(r)
    }
    function fullRestore() { return JSON.stringify(full(_restore)) }
}
'''

_LANG_PY = r'''
import importlib.util, re as _re
from electrum import i18n
from electrum.gui.common_qt.i18n import ElectrumTranslator
lang = args['lang']
_ell = set()
if lang != 'en_UK':
    spec = importlib.util.spec_from_file_location('tool', os.path.join('contrib', 'platurum', 'locale', 'i18n_tool.py'))
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    fork, empty = os.path.join(tmp, 'fork'), os.path.join(tmp, 'empty')
    os.makedirs(empty, exist_ok=True)
    po = os.path.join('contrib', 'platurum', 'locale', 'po', lang + '.po')
    tool.compile_po(po, os.path.join(fork, lang, 'LC_MESSAGES', 'platurum.mo'))
    i18n.FORK_LOCALE_DIR, i18n.LOCALE_DIR = fork, empty
    for m in _re.finditer(r'^msgstr "(.*)"$', open(po, encoding='utf-8').read(), _re.M):
        if m.group(1).endswith('…'):
            _ell.add(m.group(1))
translator = ElectrumTranslator()
app.installTranslator(translator)
i18n.set_language(lang)
engine.retranslate()
settle()
'''

# the after-press waits poll for the state (a hang guard of 30 s, never a duration asserted); the values are asserted after
_PRESS_PY = r'''
def until(cond, limit=30.0):
    t0 = time.monotonic()
    while time.monotonic() - t0 < limit:
        settle(0.05)
        if cond():
            break
    settle(0.3)

def error_shown():
    e = json.loads(w.restoreError())
    return bool(e and e['visible'] and e['text'])

THE_BACKUP.documents = __import__('electrum.gui.qml.qesaf', fromlist=['x']).get_documents()
out['ellipsisCatalogue'] = sorted(_ell)
out['full'] = {}
for key, mode in args['modes']:
    if key in ('empty', 'busy', 'noservices', 'ticked'):
        b.set(**mode)
        settle()
        out['full'][key + ':page'] = json.loads(w.fullPage())
        w.openSheetForMeasure()
        settle(0.8)
        out['full'][key + ':sheet'] = json.loads(w.fullSheetAndClose())
        settle(0.3)
b.log.clear()
b.set(rows='none', present=True, available=True, busy=False, error='')
settle()
out['press'] = {'page': w.pressPageCloud()}
settle()
out['press']['pageLog'] = list(b.log)
b.log.clear()
out['press']['sheet'] = w.pressSheetCloud()
settle()
out['press']['sheetLog'] = list(b.log)
b.log.clear()
out['full']['restore_before'] = json.loads(w.fullRestore())
n0 = len(cloud.cloud_calls())
out['press']['find'] = w.pressRestore('channelBackupRestoreCloud')
until(lambda: len(cloud.cloud_calls()) - n0 >= 2 and error_shown())
out['press']['findCalls'] = [c[0] for c in cloud.cloud_calls()[n0:]]
out['afterFind'] = json.loads(w.measureRestore())
out['afterFindError'] = json.loads(w.restoreError())
out['full']['restore_after'] = json.loads(w.fullRestore())
out['press']['again'] = w.pressRestore('channelBackupRestoreCloudAgain')
until(lambda: len(cloud.cloud_calls()) - n0 >= 4 and error_shown())
out['press']['againCalls'] = [c[0] for c in cloud.cloud_calls()[n0:]]
out['press']['forgotten'] = cloud.forgotten
'''


def run_press(lang, setting=150):
    scene = cp._SCENE.rstrip()
    assert scene.endswith('}')
    scene = scene[:-1] + _PRESS_QML
    m_lang, m_press = 'out = {}\nb = THE_BACKUP\n', "out['cloudCalls'] = "
    assert cp._SCRIPT.count(m_lang) == 1 and cp._SCRIPT.count(m_press) == 1
    script = cp._SCRIPT.replace(m_lang, _LANG_PY + m_lang, 1).replace(m_press, _PRESS_PY + m_press, 1)
    with tempfile.TemporaryDirectory(prefix='cloud-place-press-') as d:
        path = os.path.join(d, 'scene.qml')
        with open(path, 'w', encoding='utf-8') as f:
            f.write(scene)
        argf = os.path.join(d, 'args.json')
        with open(argf, 'w', encoding='utf-8') as f:
            json.dump(dict(m3=cp.M3, scene=path, setting=setting, cloud=True, modes=cp.MODES, lang=lang), f)
        proc = subprocess.run([sys.executable, '-c', script, argf], capture_output=True, text=True, cwd=cp.ROOT,
                              env=dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material'),
                              timeout=600)
    line = next((l for l in proc.stdout.splitlines() if l.startswith('JSON ')), None)
    if line is None:
        raise AssertionError(lang + ': no result:\n' + proc.stdout[-2000:] + proc.stderr[-4000:])
    return json.loads(line[5:])


S_NODRIVE = 'There is no backup of this wallet in Google Drive.'
OK_ELLIPSIS_EN = {'Connecting Google Drive…', 'Checking Google Drive…', 'Checking the file…'}


class TestTheDriveControlsPressedAndWhole(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        with ThreadPoolExecutor(max_workers=WORKERS) as pool:
            cls.res = dict(zip(LANGS, pool.map(run_press, LANGS)))
        out = os.environ.get('CLOUD_PLACE_PRESS_OUT')
        if out:
            with open(out, 'w', encoding='utf-8') as f:
                json.dump(cls.res, f, ensure_ascii=False, indent=1)

    def test_the_scenes_ran(self):
        self.assertIn('en_UK', self.res)
        for lang, r in self.res.items():
            self.assertEqual((lang, None, []), (lang, r.get('error'), r['warnings']))

    def test_the_drive_rows_call_addCloud_and_stay_unticked(self):
        p = self.res['en_UK']['press']
        self.assertEqual(('pressed checked=false', ['addCloud'], 'pressed checked=false', ['addCloud']),
                         (p['page'], p['pageLog'], p['sheet'], p['sheetLog']))

    def test_find_in_drive_asks_the_consent_then_the_folder(self):
        p = self.res['en_UK']['press']
        self.assertEqual(('pressed', ['connect', 'list_backups']), (p['find'], p['findCalls']))

    def test_after_an_empty_find_the_page(self):
        r = self.res['en_UK']
        a = r['afterFind']
        self.assertEqual({'visible': True, 'text': S_NODRIVE}, r['afterFindError'])
        self.assertEqual((True, True, 'Try another account'), (a['cloud']['visible'], a['again']['visible'],
                                                               a['again']['headline']))
        self.assertLess(a['cloud']['y'], a['again']['y'])
        self.assertLess(a['again']['y'], a['file']['y'])

    def test_try_another_account_forgets_and_asks_again(self):
        p = self.res['en_UK']['press']
        self.assertEqual(('pressed', 1, ['connect', 'list_backups', 'connect', 'list_backups']),
                         (p['again'], p['forgotten'], p['againCalls']))

    def test_nothing_cut_in_any_language(self):
        bad = {}
        for lang, r in self.res.items():
            ok = OK_ELLIPSIS_EN | set(r['ellipsisCatalogue'])
            for state, drawn in r['full'].items():
                for d in drawn:
                    t = d['text']
                    if d['truncated'] or d['outside'] or (t.endswith('…') and t not in ok):
                        bad.setdefault(lang, []).append((state, t[:80], d['truncated'], d['outside']))
        self.maxDiff = None
        self.assertEqual({}, bad)
        # never an empty pass: the after-find state drew the new rows in every language
        for lang, r in self.res.items():
            self.assertEqual((lang, True, True), (lang, r['afterFind']['again']['visible'],
                                                  r['afterFindError']['visible']))
