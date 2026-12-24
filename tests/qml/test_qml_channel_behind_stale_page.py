"""track behind-stale (BR-334), round 1: the cell owed by reviewer A's predicted break P-A′ (lens 7 point 2): the channel
page's second line of a behind channel in its STEADY state — after the writer's round has written the channel `stale`.

W4 of the track reads the line only while the package still holds the channel `clean` (the mark put after the last
round, no round since), so a reorder of channel_state_line that tests `stale` before `final or behind` stays green there
and shows «Payment in progress» for every behind channel once its next round lands (go-ahead decision 1, D3 = A′: a LIVE
behind channel's second line is the existing «cannot be used to close it yourself»).

Behaviour, real objects (the harness of tests/qml/test_qml_channel_state_backup.py): a real channel, a file place, the
writer's own rounds; the mark through the core's writer (LNWallet.note_channels_behind on the asyncio loop), whose own
channel event starts the round that writes x `stale` — the cell requests no round. Expected values typed here: the kinds
from plan v1 D1, the English line from decision 1 of the go-ahead.

Written by review B of behind-stale (red by assertion under P-A′, green on the tip ee85f0f31 three times —
.apk-build/evidence/behind-stale/review-B/cells/); added to tests/qml/ by the coordinator (round 1, cause: proof).
"""
from electrum.lnutil import LOCAL

from .test_qml_channel_behind_stale import _Behind

FINAL_LINE = 'The saved state of this channel cannot be used to close it yourself'


class TestTheBehindPageSteady(_Behind):

    async def test_w4s_the_line_after_the_round_wrote_stale(self):
        lw = self.alice()
        x, _tx = self.pair(lw, own=True)
        path = self.file()
        self.add_place(lw, path)
        b = self.make(lw)
        await self.until(lambda: self.place(lw)['written_hash'] is not None and self.complete_states(lw, path) is not None)
        self.assertEqual(('clean', 0), ((await self.states_when(lw, path))[x.channel_id].kind, x.get_latest_ctn(LOCAL)))
        # the core's mark: a place holds ctn 2 of x (two ahead of our 0), its static record names x's node
        self.assertEqual([x.channel_id], lw.note_channels_behind({x.channel_id: (2, False, x.node_id)}))

        def steady():
            states = self.complete_states(lw, path) or {}
            pkg = b.package().states or {}
            return (x.channel_id in states and states[x.channel_id].kind == 'stale'
                    and x.channel_id in pkg and pkg[x.channel_id].kind == 'stale')
        await self.until(steady)  # a hang guard: the round comes from the mark's own event
        lines = b.detailsFor(x.channel_id.hex()).split('\n')
        self.assertEqual((True, 'stale', 'stale', FINAL_LINE),
                         (x.is_behind(), (await self.states_when(lw, path))[x.channel_id].kind,
                          b.package().states[x.channel_id].kind, lines[1] if len(lines) > 1 else ''))
        b.stop(join=3)
