"""Platurum, track backup-honest (BR-470, plan v2 D4, check F11, recheck n6): the line of a repeated rollback is drawn on the
«Channel backup» page WHOLE — in the state card and under its place — on a 360 dp phone, and is gone once the place has had
its clean writes.

Behaviour, over the REAL ChannelBackupPage.qml in the scene and script of tests/qml/test_qml_channel_backup_ui.py (the app's
style, the real QEConfig for the text size and the theme, the app's translator over the shipped catalogue), with the
scene extended as tests/qml/test_qml_channel_backup_fits.py extends it (every drawn text item with Qt's `truncated`). The
state and the rows are COMPUTED by the real qechannelbackup (backup_state, QEChannelBackup._row_of) from a store whose
place — a Nextcloud file with a real-length name, `platurum-channels-1a2b3c4d5e6f (1).txt` — holds two rollback marks within
the window (2 and 3 days old, the times chosen here) and `clean_writes` 0, or 3. Measured, in LANGS at RUNS:
- clean_writes 0: the expected line is drawn exactly twice on the page (the card and the place), never cut (fits' `cut`),
  and nothing of the page reaches past the window's width; of the page's items named `channelBackupPageRollback` (one per
  place row) the place's is shown, the other place's not;
- clean_writes 3: the line is drawn nowhere, and no item named `channelBackupPageRollback` is shown (review B N3).
Expected texts: the catalogue's translations, typed here by hand (LINE), with the file name and the date this cell formats
itself (`%Y-%m-%d %H:%M` of the later mark, local time — the row's «last written» style).
"""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest

from . import test_qml_channel_backup_ui as ui
from . import test_qml_channel_backup_fits as fits

RUNS = [(s, t) for s in (100, 150) for t in ('light', 'dark')]
LANGS = ('en_UK', 'ru_RU', 'de_DE', 'el_GR', 'uk_UA')
NAME = 'platurum-channels-1a2b3c4d5e6f (1).txt'
LINE = {  # typed by hand from contrib/platurum/locale/po (en_UK: the source text)
    'en_UK': 'The sync app returned an older copy of “{}” ({}). If this keeps happening, check that the sync app finishes '
             'uploading and does not bring back old versions.',
    'ru_RU': 'Программа синхронизации вернула более старую версию файла «{}» ({}). Если это повторяется, проверьте, что '
             'программа синхронизации завершает отправку файла и не возвращает старые версии.',
    'de_DE': 'Die Sync-App hat eine ältere Kopie von „{}“ zurückgespielt ({}). Wenn das immer wieder passiert, prüfen Sie, '
             'ob die Sync-App das Hochladen abschließt und keine alten Versionen zurückspielt.',
    'el_GR': 'Η εφαρμογή συγχρονισμού επανέφερε ένα παλαιότερο αντίγραφο του «{}» ({}). Αν αυτό συνεχίσει να συμβαίνει, '
             'ελέγξτε ότι η εφαρμογή συγχρονισμού ολοκληρώνει την αποστολή του αρχείου και δεν επαναφέρει παλιές εκδόσεις.',
    'uk_UA': 'Застосунок синхронізації повернув старішу копію «{}» ({}). Якщо це повторюється, перевірте, що застосунок '
             'синхронізації завершує надсилання файлу й не повертає старі версії.',
}

_VIEWS_OLD = "    return [as_map(s2), as_map(s3), as_map(s5)], rows\n"
_VIEWS_NEW = r'''    rb = args.get('rollback')
    if rb is not None:
        place = dict(cbm.PLACE_DEFAULTS, id='f1', name=rb['name'], provider='Nextcloud',
                     uri='content://com.nextcloud.client.documents/document/wallet%2Fa.txt', written_hash=H.hex(),
                     written_seq=2, written_ts=int(time.time()) - 60, written_ids=[CID.hex()], rollbacks=rb['marks'],
                     clean_writes=rb['clean'])
        other = dict(store['places'][1], error=None)
        s8 = cbm.backup_state(dict(store, places=[place]), pkg_in, nokeys=False, verified={'f1'}, locked=False,
                              node_alias=alias)
        rows = [cbm.QEChannelBackup._row_of(None, dict(p, checking=False), pkg_in, {'f1'}, in_sheet=True)
                for p in (place, other)]
        return [as_map(s8)], rows
    return [as_map(s2), as_map(s3), as_map(s5)], rows
'''
_LOOP_OLD = "    for i in range(3):\n"
_LOOP_NEW = "    for i in range(len(daemon._w._b._states)):\n"
# review B N3: the page's rollback items by their objectName — how many, and how many shown
_ROWS = [
    ("        var localNotes = [], rowDividers = []\n", "        var localNotes = [], rowDividers = [], rollbackRows = []\n"),
    ("            if (item.objectName === 'channelBackupPageRowDivider' && item.visible) rowDividers.push(item)\n",
     "            if (item.objectName === 'channelBackupPageRowDivider' && item.visible) rowDividers.push(item)\n"
     "            if (item.objectName === 'channelBackupPageRollback') rollbackRows.push(item.visible === true)\n"),
    ("            stateNoteShown: stateNote ? stateNote.visible : null,\n",
     "            stateNoteShown: stateNote ? stateNote.visible : null, rollbackRows: rollbackRows,\n"),
]


def run(setting, theme, rollback):
    scene_text = ui._SCENE
    for old, new in fits._EDITS + _ROWS:
        assert scene_text.count(old) == 1, old
        scene_text = scene_text.replace(old, new)
    script = ui._SCRIPT
    for old, new in ((_VIEWS_OLD, _VIEWS_NEW), (_LOOP_OLD, _LOOP_NEW)):
        assert script.count(old) == 1, old
        script = script.replace(old, new)
    with tempfile.TemporaryDirectory(prefix='backup-rollback-') as d:
        scene = os.path.join(d, 'scene.qml')
        with open(scene, 'w', encoding='utf-8') as f:
            f.write(scene_text)
        argf = os.path.join(d, 'args.json')
        with open(argf, 'w', encoding='utf-8') as f:
            json.dump(dict(m3=ui.M3, scene=scene, setting=setting, theme=theme, langs=list(LANGS), rollback=rollback), f)
        proc = subprocess.run([sys.executable, '-c', script, argf], capture_output=True, text=True, cwd=ui.ROOT,
                              env=dict(os.environ, QT_QPA_PLATFORM='offscreen', QT_QUICK_CONTROLS_STYLE='Material'),
                              timeout=900)
    line = next((l for l in proc.stdout.splitlines() if l.startswith('JSON ')), None)
    if line is None:
        raise AssertionError('no result:\n' + proc.stdout[-2000:] + proc.stderr[-4000:])
    return json.loads(line[5:])


class TestTheRollbackLineIsDrawnWhole(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        now = int(time.time())
        cls.marks = [now - 3 * 24 * 3600, now - 2 * 24 * 3600]
        cls.date = time.strftime('%Y-%m-%d %H:%M', time.localtime(cls.marks[-1]))
        cls.runs = {(key, clean): run(*key, dict(name=NAME, marks=cls.marks, clean=clean))
                    for key in RUNS for clean in (0, 3)}

    def views(self, clean):
        for (key, c), r in self.runs.items():
            if c != clean:
                continue
            self.assertIsInstance(r, list, r)
            self.assertEqual(len(LANGS) + 1, len(r))   # one state per language + the page's switch
            for one in r[:-1]:
                yield key, one, one['before']

    def test_the_line_twice_and_whole(self):
        n = 0
        for key, one, v in self.views(0):
            n += 1
            expected = LINE[one['lang']].format(NAME, self.date)
            drawn = [d for d in v['pageDrawn'] if d['text'] == expected]
            rows = v['rollbackRows']
            with self.subTest(key=key, lang=one['lang']):
                # the place's own item shown, the other place's not (the lookup finds both)
                self.assertEqual((2, [], [], 1, 2), (len(drawn), fits.cut(drawn), v['pageBad'], rows.count(True), len(rows)))
        self.assertEqual(len(RUNS) * len(LANGS), n)

    def test_gone_after_the_clean_writes(self):
        n = 0
        for key, one, v in self.views(3):
            n += 1
            expected = LINE[one['lang']].format(NAME, self.date)
            rows = v['rollbackRows']
            texts = [d['text'] for d in v['pageDrawn']]
            with self.subTest(key=key, lang=one['lang']):
                # review B N3: not only the exact text — no rollback item of the page is shown at all
                self.assertEqual((0, 0, 2), (texts.count(expected), rows.count(True), len(rows)))
        self.assertEqual(len(RUNS) * len(LANGS), n)


if __name__ == '__main__':
    unittest.main()
