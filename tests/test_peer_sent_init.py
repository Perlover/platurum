"""Platurum, track upstream-490 (BR-639; plan v1 D5, cell C3): `Peer._sent_init` — upstream 4.9.0 (#11316) removed the
attribute; Platurum's close request from a channel backup (lnworker._request_force_close_from_backup_body, BR-270 F2)
reads it to tell «the node was online» from «not reached». Restored: False until our init went out, True after.

Behaviour: the suite's own pair of real Peer objects over mock transports (tests/test_lnpeer.py's harness, its base
class only — no cell of it runs here), both message loops running until both `initialized` futures resolve. The
expected values are literals: (False, False) before, (True, True) after.

Timing (fix round 1 of the track, cold review A's A1 — its probe P2, taken as it was): the flag must say «the handshake
finished and our init went out» WHATEVER the node does next — a modified node may finish the handshake and then
withhold its own init, or hang up; set only once their init arrived, such an online node would count as «not
reached». A real Peer over a real LNTransport against a responder that completes the Noise handshake and then
(a) never sends init, (b) disconnects; control (c) the connection is refused. Expected by hand: True, True, False.
"""
import asyncio
from unittest import mock

from aiorpcx import timeout_after
from electrum_ecc import ECPrivkey

from electrum.lnpeer import Peer
from electrum.lntransport import LNPeerAddr, LNTransport, LNResponderTransport

from . import lnhelpers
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


class TestSentInitTiming(tlp.TestPeer):

    async def test_sent_init_after_the_handshake_whatever_the_node_does_next(self):
        lnworker = self.create_mock_lnwallet(name='alice')
        remote_key = ECPrivkey.generate_random_key()
        remote_pubkey = remote_key.get_public_key_bytes()

        async def sent_init_after(port: int) -> bool:
            peer_addr = LNPeerAddr('127.0.0.1', port, remote_pubkey)
            transport = LNTransport(lnworker.node_keypair.privkey, peer_addr, e_proxy=None)
            peer = Peer(lnworker, remote_pubkey, transport)
            task = asyncio.create_task(peer.main_loop())
            try:
                async with timeout_after(5):  # a hang guard
                    try:
                        await peer.initialized
                    except BaseException:
                        pass
                    try:
                        await task
                    except BaseException:
                        pass
            finally:
                if not task.done():
                    task.cancel()
            return peer._sent_init

        async def start_remote(*, disconnect_after_handshake: bool) -> asyncio.Server:
            async def cb(reader, writer):
                await LNResponderTransport(remote_key.get_secret_bytes(), reader, writer).handshake()
                if not disconnect_after_handshake:
                    await reader.read()  # stays connected until we hang up, never sends init
                writer.close()
            return await asyncio.start_server(cb, '127.0.0.1', port=None)

        got = []
        with mock.patch('electrum.lnpeer.LN_P2P_NETWORK_TIMEOUT', 0.5):
            async with await start_remote(disconnect_after_handshake=False) as server:
                got.append(await sent_init_after(server.sockets[0].getsockname()[1]))
            async with await start_remote(disconnect_after_handshake=True) as server:
                got.append(await sent_init_after(server.sockets[0].getsockname()[1]))
            got.append(await sent_init_after(lnhelpers.find_free_port()))  # control: refused
        self.assertEqual([True, True, False], got)
