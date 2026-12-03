"""Platurum, BR-346 (track light-fdroid-texts): a «Google Drive» place kept by a person who moved from the build with a cloud to
the build without one (qecloud.NoCloud — the F-Droid build). Nobody withdrew any access there: the build has no Drive at all.
Its place says ONE line — typed below from the brief's acceptance, never read from the code — in Settings, in the sheet and on
the backup card; the build with a cloud keeps its old lines; the way out (Settings → untick the place) still works.

Behaviour cells, over the REAL router (qesaf.get_documents()), the REAL QEChannelBackup and a mock LN wallet:
- N1 NoCloud + a stored Drive place: the writer's own round meets the missing cloud (the stored error is 'no_access', produced
  by the real flow, not set by hand); the Settings row, the sheet's row and the card's line equal the new literal; the place
  is then removed in Settings and the store holds no place.
- N2 the same stored place, line by line, for every stored error a place kept from the other build can carry: NoCloud → the
  new literal everywhere; a cloud installed (qecloud.PlainCloud, the build with Drive) → the lines of plan v2 §5 as before;
  the same cloud on a phone without Google services (present, not available: still the build with Drive) → the same old
  lines. Fix round 1 (review B): also the badge of the opening window and the place sheet's «Where» / «Folder» — NoCloud:
  the new literal and no «Folder» (this build restores from no Drive); with a cloud: as before.
No cell reads product source as text (no linter here).
"""
from electrum.gui.qml import qecloud
from electrum.gui.qml import qesaf
from electrum.gui.qml import qechannelbackup as cbm
from electrum.gui.qml import qechannelgate as gm

from .test_qml_channel_backup_writer import _Case as _WriterCase
from .test_qml_cloud_place import _Cloud, name_of

# BR-346 acceptance (brief light-fdroid-texts, item 2), en
S_NOCLOUD = 'This version of the app has no Google Drive. Save the backup to a file.'
# the build with a cloud, unchanged (typed from plan v2 §5 of track cloud-place, as test_qml_cloud_place types them)
S_ST_NOACCESS = 'No access: access to Google Drive was withdrawn'
S_ST_GONE = 'No access: the file in Google Drive was deleted'
S_CARD_NOACCESS = 'Google Drive: access to the account was withdrawn. New changes are only on this phone.'
S_CARD_GONE = 'Google Drive: the backup file was deleted from it. New changes are only on this phone.'
S_CARD_OFFLINE = 'Google Drive does not answer. New changes are only on this phone for now.'
# fix round 1: the badge (open-gate design v2 §2.1 «No access to {}», the place «Google Drive» of cloud-place plan v2 D4) and
# the place sheet (backup-place-card design v2 §5, as test_qml_backup_place_card_scene types them)
S_BADGE_NOACCESS = 'No access to Google Drive'
S_SHEET_WHERE = 'Google Drive · hidden app folder'
S_SHEET_FOLDER = ('A hidden folder of the app in Google Drive. The Drive app does not show it; the wallet finds it when '
                  'you restore from Google Drive, also on a new phone with the same Google account.')


class TestNoCloud(_Cloud, _WriterCase):
    maxDiff = None  # a red names every line that differs

    async def test_n1_the_place_says_the_build_has_no_drive(self):
        lw = self.alice()
        self.pair(lw, own=True)
        self.make(lw, self.seam(None), start=False)  # NoCloud: nothing installed
        self.assertEqual(False, qecloud.get_cloud().present)
        self.add_drive_place(lw, 'drive:0123abcd', pid='d1', name=name_of(lw))
        b = self.make(lw, qesaf.get_documents())
        await self.until(lambda: self.place(lw, 'd1').get('error') == 'no_access' and not self.place(lw, 'd1').get('checking'))
        self.assertEqual('no_access', self.place(lw, 'd1')['error'])
        settings = [(r['id'], r['status']) for r in b.places]
        card = b.state
        b.beginEdit()
        sheet = [(r['id'], r['status']) for r in b.draftPlaces]
        self.assertEqual(([('d1', S_NOCLOUD)], [('d1', S_NOCLOUD)], 3, [S_NOCLOUD]),
                         (settings, sheet, card['number'], card['lines']))
        # the way out: Settings → untick the place
        b.removeDraftPlace('d1')
        b.commitIfValid()
        self.assertEqual([], self.raw_places(lw))

    async def test_n2_the_lines_with_and_without_a_cloud(self):
        lw = self.alice()
        own, _t = self.pair(lw, own=True)
        package = cbm.Package(b'\x11' * 32, frozenset([own.channel_id]), frozenset(), frozenset([own.channel_id]), 1)
        place = dict(cbm.PLACE_DEFAULTS, id='d1', uri='drive:0123abcd', name=name_of(lw))

        def lines():
            out = {}
            for err in ('no_access', 'gone'):
                p = dict(place, error=err)
                store = dict(cbm.default_store(), places=[p])
                v = cbm.backup_state(store, package, nokeys=False, verified=set(), locked=False, node_alias=lambda c: 'N')
                out[err] = (cbm.place_status_text(p, package, set(), in_sheet=False),
                            cbm.place_status_text(p, package, set(), in_sheet=True), v.number, v.lines)
                out['badge ' + err] = gm.badge_view(store, nokeys=False)['line']
            out['io'] = cbm._failing_place_line(dict(place, error='io'))[0]
            out['never written'] = cbm.place_status_text(place, package, set(), in_sheet=False)
            row = cbm.QEChannelBackup._row_of(None, place, package, set(), in_sheet=True)
            out['sheet'] = (row['where'], row['folder'])
            return out

        self.make(lw, self.seam(None), start=False)
        self.assertEqual({'no_access': (S_NOCLOUD, S_NOCLOUD, 3, [S_NOCLOUD]),
                          'gone': (S_NOCLOUD, S_NOCLOUD, 3, [S_NOCLOUD]),
                          'io': S_NOCLOUD, 'never written': S_NOCLOUD,
                          'badge no_access': S_NOCLOUD, 'badge gone': S_NOCLOUD, 'sheet': (S_SHEET_WHERE, '')}, lines())
        old = {'no_access': (S_ST_NOACCESS, S_ST_NOACCESS, 3, [S_CARD_NOACCESS]),
               'gone': (S_ST_GONE, S_ST_GONE, 3, [S_CARD_GONE]),
               'io': S_CARD_OFFLINE, 'never written': 'Waiting to be written',
               'badge no_access': S_BADGE_NOACCESS, 'badge gone': S_BADGE_NOACCESS, 'sheet': (S_SHEET_WHERE, S_SHEET_FOLDER)}
        qecloud.set_cloud(self.new_cloud())  # the build with Drive
        self.assertEqual(old, lines())
        # the build with Drive on a phone without Google services (review B): its cloud is there but cannot work here — the
        # old lines, never the line of the build without Drive
        cloud = self.new_cloud()
        cloud.is_available = False
        qecloud.set_cloud(cloud)
        self.assertEqual((True, False), (qecloud.get_cloud().present, qecloud.get_cloud().available()))
        self.assertEqual(old, lines())
