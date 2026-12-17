"""Platurum, track upstream-490 (BR-639; plan v1 D5, cell C3): `Peer._sent_init` — upstream 4.9.0 (#11316) removed the
attribute; Platurum's close request from a channel backup (lnworker._request_force_close_from_backup_body, BR-270 F2)
reads it to tell «the node was online» from «not reached». Restored: False until our init went out, True after.

Behaviour: the suite's own pair of real Peer objects over mock transports (tests/test_lnpeer.py's harness, its base
class only — no cell of it runs here), both message loops running until both `initialized` futures resolve. The
expected values are literals: (False, False) before, (True, True) after.
"""
import asyncio

from . import test_lnpeer as tlp


class TestSentInit(tlp.TestPeer):

    async def test_c3_sent_init_is_set_by_the_handshake(self):
        graph = self.prepare_chans_and_peers_in_graph(self.GRAPH_DEFINITIONS['single_chan'])
        p1, p2 = graph.peers.values()
        before = (p1._sent_init, p2._sent_init)
        loops = asyncio.gather(p1._message_loop(), p2._message_loop())
        try:
            await asyncio.wait_for(asyncio.gather(p1.initialized, p2.initialized), 10)
            after = (p1._sent_init, p2._sent_init)
        finally:
            loops.cancel()
        self.assertEqual(((False, False), (True, True)), (before, after))
