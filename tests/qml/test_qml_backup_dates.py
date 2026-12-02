"""Platurum, batch backup-dates (BR-356): the dates of the channel-backup texts are written as the History tab writes
them — an older date `yyyy-MM-dd HH:mm`, a date of today `HH:mm`, local time — whatever the process locale.

Behaviour (the real text functions of electrum/gui/qml/qechannelbackup.py over stores, places and packages built here,
in a subprocess with its own time zone): each of the seven places a date is shown in —
- backup_state, state 5 (the line of a place waiting to be written: «… · last written {}»),
- backup_state, state 6 («Sent manually: {}»),
- backup_state, state 8 («{place} · {}»),
- place_status_text («Written {}» in Settings, «written {}» in the sheet),
- QEChannelBackup._details_first (the channel page: «In the channel backup · {}, {}»),
- channel_state_line, written («State written · No. {} · {}») — an older date and a date of today,
- channel_state_line, behind («State not written since {}»)
— with the process locale the app sets (en_GB, electrum/gui/qml/__init__.py) and with ru_RU and ar_EG as the process
locale (QLocale.setDefault, as the app does): the same text in all three.
«Today» is the LOCAL day (review round 1, F1): _fmt_when over the four minutes around the two local midnights of today —
00:01 and 23:59 of today, 23:59 of the day before, 00:01 of the day after, made in the subprocess from its local
midnight of today — in the same three process locales. A local midnight of UTC+05:30 falls inside a UTC day, so a
«today» judged by the UTC day instead of the local date gets some of the four wrong whatever the hour the cell runs at.
The subprocess does its work again if its local date changed while it ran (a run across midnight).
The time zone of the subprocess is UTC+05:30 (POSIX TZ, no time zone database needed): the dates are local time — the
second instant is already 25 November there and still 24 November in UTC.
Expected values: literals computed outside the code under test with GNU date —
`TZ=PLT-5:30 date -d @1764004500 '+%Y-%m-%d %H:%M'` → 2025-11-24 22:45 (UTC: 17:15),
`TZ=PLT-5:30 date -d @1764016800 '+%Y-%m-%d %H:%M'` → 2025-11-25 02:10 (UTC: 2025-11-24 20:40);
the date of today: 14:05 local of the current day (the subprocess makes that instant with time.mktime) → «14:05»;
the four minutes around the local midnights: «00:01» and «23:59» typed here, the dates of the day before and the day
after: the subprocess's local date minus and plus one day by datetime.date in this process (never by the code under
test);
the English texts of the strings (the app's language is not set: English).
"""
import datetime
import json
import os
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TZ = 'PLT-5:30'          # POSIX: UTC+05:30
T1 = 1764004500          # 2025-11-24 22:45 at UTC+05:30
T2 = 1764016800          # 2025-11-25 02:10 at UTC+05:30
LOCALES = ('en_GB', 'ru_RU', 'ar_EG')

_SCRIPT = r'''
import json, sys, time, types
from PyQt6.QtCore import QLocale
from electrum.lnutil import ChannelStateSummary
from electrum.gui.qml import qechannelbackup as cbm

args = json.loads(sys.argv[1])
T1, T2 = args['t1'], args['t2']
CID = b'\x01' * 32
H1, H2, D1 = b'\xa1' * 32, b'\xa2' * 32, b'\xd1' * 32

def pkg(saved_at):
    return cbm.Package(H2, frozenset([CID]), frozenset(), frozenset([CID]), 1, static_hash=H1,
                       states={CID: ChannelStateSummary(ctn=3, kind='clean', digest=D1, saved_at=saved_at)})

def place(**kw):
    return dict(cbm.PLACE_DEFAULTS, id='f1', name='a.txt', written_ids=[CID.hex()], **kw)

def state(store_kw, places, verified):
    store = dict(cbm.default_store(), places=places, **store_kw)
    return cbm.backup_state(store, pkg(T1), nokeys=False, verified=verified, locked=False,
                            node_alias=lambda c: 'node', now=T2 + 60)

written = place(written_hash=H2.hex(), written_ts=T1,
                written_state={'hash': H2.hex(), 'static': H1.hex(), 'states': {CID.hex(): [3, 'clean', T1]}})
behind = place(written_hash=H2.hex(), written_ts=T1,
               written_state={'hash': H2.hex(), 'static': H1.hex(), 'states': {CID.hex(): [2, 'clean', T1]}})
waiting = place(written_hash=H1.hex(), written_ts=T1)    # the channel states moved on: state 5

def run(day):
    TODAY = int(time.mktime(day + (14, 5, 0, 0, 0, -1)))
    MIDNIGHT = int(time.mktime(day + (0, 0, 0, 0, 0, -1)))    # the local midnight that starts today
    written_today = place(written_hash=H2.hex(), written_ts=TODAY, written_state={
        'hash': H2.hex(), 'static': H1.hex(), 'states': {CID.hex(): [3, 'clean', TODAY]}})
    out, edges = {}, {}
    for loc in args['locales']:
        QLocale.setDefault(QLocale(loc))
        s5, s6, s8 = state({}, [waiting], {'f1'}), state({'shared_ts': T2}, [], set()), state({}, [written], {'f1'})
        out[loc] = {
            'state5': [s5.number, s5.lines[1]],
            'state6': [s6.number, s6.lines[1]],
            'state8': [s8.number, s8.lines[0]],
            'settings': cbm.place_status_text(written, pkg(T1), {'f1'}, in_sheet=False, now=T2 + 60),
            'sheet': cbm.place_status_text(written, pkg(T1), {'f1'}, in_sheet=True, now=T2 + 60),
            'details': cbm.QEChannelBackup._details_first(types.SimpleNamespace(_verified={'f1'}), CID, [written]),
            'line_written': cbm.channel_state_line(CID, pkg(T1), [written], {'f1'}, None, T2 + 60),
            'line_today': cbm.channel_state_line(CID, pkg(TODAY), [written_today], {'f1'}, None, TODAY + 60),
            'line_behind': cbm.channel_state_line(CID, pkg(T2), [behind], {'f1'}, None, T2 + 60),
        }
        # F1: the four minutes around the two local midnights of today (the time zone has no summer time)
        edges[loc] = {
            'today 00:01': cbm._fmt_when(MIDNIGHT + 60),
            'today 23:59': cbm._fmt_when(MIDNIGHT + 24 * 3600 - 60),
            'the day before 23:59': cbm._fmt_when(MIDNIGHT - 60),
            'the day after 00:01': cbm._fmt_when(MIDNIGHT + 24 * 3600 + 60),
        }
    return out, edges

for _attempt in range(3):    # again if the local date changed while the texts were made (a run across midnight)
    day = tuple(time.localtime()[:3])
    out, edges = run(day)
    if tuple(time.localtime()[:3]) == day:
        break
print('RESULT ' + json.dumps({'texts': out, 'edges': edges, 'today': day}))
'''


class TestBackupDates(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        env = dict(os.environ, TZ=TZ, QT_QPA_PLATFORM='offscreen')
        proc = subprocess.run([sys.executable, '-c', _SCRIPT, json.dumps({'t1': T1, 't2': T2, 'locales': LOCALES})],
                              cwd=ROOT, env=env, capture_output=True, text=True, timeout=300)
        lines = [ln for ln in proc.stdout.splitlines() if ln.startswith('RESULT ')]
        if proc.returncode != 0 or len(lines) != 1:
            raise AssertionError(f'the subprocess failed (rc {proc.returncode}):\n{proc.stdout[-3000:]}\n{proc.stderr[-3000:]}')
        res = json.loads(lines[0][len('RESULT '):])
        cls.out, cls.edges, cls.today = res['texts'], res['edges'], datetime.date(*res['today'])

    def test_every_backup_date_is_iso_local_time_in_every_process_locale(self):
        expected = {
            'state5': [5, 'a.txt · last written 2025-11-24 22:45'],
            'state6': [6, 'Sent manually: 2025-11-25 02:10'],
            'state8': [8, 'a.txt · 2025-11-24 22:45'],
            'settings': 'Written 2025-11-24 22:45',
            'sheet': 'written 2025-11-24 22:45',
            'details': 'In the channel backup · a.txt, 2025-11-24 22:45',
            'line_written': 'State written · No. 3 · 2025-11-24 22:45',
            'line_today': 'State written · No. 3 · 14:05',
            'line_behind': 'State not written since 2025-11-25 02:10',
        }
        self.assertEqual(sorted(LOCALES), sorted(self.out))
        for loc in LOCALES:
            with self.subTest(locale=loc):
                self.assertEqual(expected, self.out[loc])

    def test_today_is_the_local_day_not_the_utc_day(self):  # review round 1, F1
        one_day = datetime.timedelta(days=1)
        expected = {
            'today 00:01': '00:01',
            'today 23:59': '23:59',
            'the day before 23:59': f'{(self.today - one_day).isoformat()} 23:59',
            'the day after 00:01': f'{(self.today + one_day).isoformat()} 00:01',
        }
        self.assertEqual(sorted(LOCALES), sorted(self.edges))
        for loc in LOCALES:
            with self.subTest(locale=loc):
                self.assertEqual(expected, self.edges[loc])


if __name__ == '__main__':
    unittest.main()
