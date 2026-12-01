"""Platurum, BR-260 slice 2a (track cloud-place, fix round 1: review B F4 — adopted from reviewer B's cell
`.apk-build/evidence/cloud-place/review-B/cells/test_review_b_switch.py`): acceptance item 2 — Settings' switch line
(«Moving to the F-Droid version?…») only in the build with a cloud and only with a Drive place. P7 asserts it with no
place and with a Drive place, never with a FILE place only.

Behaviour, over the REAL QEChannelBackup, PlainCloud behind the real router: with a cloud and one file place, `switchShown`
is False; the same wallet with a Drive place added (stored in the shape the product writes — fix round 1 F6) → True.
Red under a break (review B, `.apk-build/evidence/cloud-place/review-B/out/mut-mb5_switch_any_place.log`): `switchShown`
true for ANY place → this cell red by its assertion, every product cell green; re-run on this cell in fix round 1's report.
"""
from . import test_qml_cloud_place as cp


class TestTheSwitchLineNeedsADrivePlace(cp._Cloud, cp._WriterCase):

    async def test_switch_not_for_a_file_place_only(self):
        lw = self.alice()
        self.add_place(lw, self.file('file.txt'), pid='f1')
        cloud = self.new_cloud()
        b = self.make(lw, self.seam(cloud), start=False)
        got = [b.switchShown]
        self.add_drive_place(lw, cloud.put(cp.name_of(lw)), pid='f2', name=cp.name_of(lw))
        got.append(b.switchShown)
        self.assertEqual([False, True], got)
