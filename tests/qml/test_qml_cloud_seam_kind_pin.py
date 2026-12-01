"""cloud-seam (BR-260 slice 1), round 1 (proof, reviewer A F5 / reviewer B B-P1; the cell written by review B, red by assertion under
PLACE_DEFAULTS['kind'] = 'place', green on da43a898d and under the deleted key). A place the sheet
stores is read as a FILE place by every build at or before 25511887d: their six filters take only `p.get('kind') == 'file'`
(25511887d:electrum/gui/qml/qechannelbackup.py:573, and :1464, :1808, :2426, qechannelgate.py:124, qechannelrestore.py:846), and their
load_store fills a missing field from PLACE_DEFAULTS, where 'kind' is 'file' (25511887d:qechannelbackup.py:81). The expected literal is
typed from those base lines, not read from the code under test."""
from electrum.gui.qml import qesaf
from electrum.gui.qml.qechannelbackup import STORE_KEY

from .test_qml_channel_backup_writer import _Case


class TestStoredKindPin(_Case):

    async def test_a_sheet_place_is_a_file_place_for_older_builds(self):
        lw = self.alice()
        self.pair(lw, own=True)
        b = self.make(lw)
        path = self.file('pin.txt')
        b.beginEdit()
        b.documents.next_create = lambda name: qesaf.PlainDocuments.uri_for(path)
        b.addFile()
        await self.until(lambda: b._draft and not b._draft['places'][-1].get('checking'))
        self.assertEqual(True, b.commitEdit())
        raw = [dict(p) for p in lw.wallet.db.get(STORE_KEY)['places']]
        # what load_store of 25511887d makes of each stored record, then its filter
        older = [dict({'kind': 'file'}, **p)['kind'] for p in raw]
        self.assertEqual((1, ['file']), (len(raw), older))
