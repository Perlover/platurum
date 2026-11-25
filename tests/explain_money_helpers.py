"""Platurum (BR-156): real channels for the cells of the explanation windows — a wallet `me` (MockLNWallet, the real
LNWallet methods) with channels made by tests/lnhelpers.create_test_channels to several peer wallets, and the knobs the
cells turn: the peer's limit per payment, the reserve the peer requires, who opened the channel, the peer's state, the
channel state, the freeze flags, trampoline mode, HTLCs in flight and the number of HTLC slots.
BR-163 (explain-money-b plan v2 E4): the reserve WE require from the peer (`recv_reserve_sat`, 0 by default as before),
our own limit per payment (`our_limit_msat`, the channel's capacity by default as before) and an incoming HTLC."""
import os
from types import SimpleNamespace

from electrum.crypto import sha256
from electrum.lnchannel import ChannelState, PeerState
from electrum.lnutil import LOCAL, REMOTE, UpdateAddHtlc

from .lnhelpers import create_test_channels


class ChannelKit:
    """me + peers; chan() adds one channel of `me` and returns it (the side of `me`)."""

    def __init__(self, testcase, n_peers=4):
        self.tc = testcase
        self.me = testcase.create_mock_lnwallet(name='me')
        self.peers = [testcase.create_mock_lnwallet(name=f'peer{i}') for i in range(n_peers)]
        self._seed = 0

    def chan(self, peer=0, *, local_msat, remote_msat, initiator=True, peer_limit_msat=None, reserve_sat=0,
             peer_state=PeerState.GOOD, state=ChannelState.OPEN, max_htlcs=5, add=True, recv_reserve_sat=0,
             our_limit_msat=None):
        self._seed += 1
        seed = sha256(b'explain-money-%d' % self._seed)
        other = self.peers[peer]
        if initiator:
            mine, theirs = create_test_channels(
                alice_lnwallet=self.me, bob_lnwallet=other, local_msat=local_msat, remote_msat=remote_msat,
                remote_max_inflight=peer_limit_msat, local_max_inflight=our_limit_msat, max_accepted_htlcs=max_htlcs,
                random_seed=seed)
        else:
            theirs, mine = create_test_channels(
                alice_lnwallet=other, bob_lnwallet=self.me, local_msat=remote_msat, remote_msat=local_msat,
                local_max_inflight=peer_limit_msat, remote_max_inflight=our_limit_msat, max_accepted_htlcs=max_htlcs,
                random_seed=seed)
        mine.config[REMOTE].reserve_sat = reserve_sat
        theirs.config[LOCAL].reserve_sat = reserve_sat
        mine.config[LOCAL].reserve_sat = recv_reserve_sat
        theirs.config[REMOTE].reserve_sat = recv_reserve_sat
        mine.peer_state = peer_state
        mine._state = state
        mine._peer = theirs  # kept for the HTLC helper
        if add:
            self.me._add_channel(mine)
        return mine

    @staticmethod
    def htlc_out(chan, amount_msat):
        """an outgoing HTLC of `me` in flight on `chan` (added on both sides, not settled)"""
        htlc = UpdateAddHtlc(payment_hash=sha256(os.urandom(32)), amount_msat=amount_msat, cltv_abs=1000, timestamp=0)
        chan.add_htlc(htlc)
        chan._peer.receive_htlc(htlc)
        return htlc

    @staticmethod
    def htlc_in(chan, amount_msat):
        """an incoming HTLC to `me` in flight on `chan` (offered by the peer, received by me, not settled)"""
        htlc = UpdateAddHtlc(payment_hash=sha256(os.urandom(32)), amount_msat=amount_msat, cltv_abs=1000, timestamp=0)
        chan._peer.add_htlc(htlc)
        chan.receive_htlc(htlc)
        return htlc

    def trampoline(self, trampoline_peers=()):
        """trampoline mode (no gossip): the core's uses_trampoline() is `not channel_db`; `trampoline_peers` (indexes)
        are the peers is_trampoline_peer() answers True for"""
        self.me.network.channel_db = None
        ids = {self.peers[i].node_keypair.pubkey for i in trampoline_peers}
        self.me.is_trampoline_peer = lambda node_id: node_id in ids

    def add_backups(self, n, state=ChannelState.OPEN):
        for i in range(n):
            cid = sha256(b'backup-%d-%d' % (self._seed, i))
            self.me._channel_backups[cid] = SimpleNamespace(channel_id=cid, get_state=lambda s=state: s)
