"""Platurum (BR-458): a small REGTEST gossip_db for scenario S4 (the stand family Ф10): invented nodes with invented
addresses (203.0.113.0/24, TEST-NET-3) and channels, written with the core's own schema and wire format; the signatures
are fake (the core does not verify stored messages when it loads them). Ported from track channel-window's mkgossip.py.

S4's expected values are the aliases written here (ALIASES), never the app's output.
Run inside the stand image with REF's tree at /ref:  python3 -I mkgossip.py <out file>
"""
import hashlib
import os
import sqlite3
import sys
import time

sys.path.insert(0, '/ref')
from electrum import constants  # noqa: E402
constants.BitcoinRegtest.set_as_network()
from electrum import channel_db  # noqa: E402
from electrum.lnmsg import encode_msg  # noqa: E402
from electrum.lnutil import ShortChannelID  # noqa: E402
from electrum.lnworker import LNWALLET_FEATURES  # noqa: E402
import electrum_ecc as ecc  # noqa: E402

# (alias, channels, msat per channel)
ALIASES = [('Big Kestrel', 30, 5_000_000_000), ('Kestrel', 20, 5_000_000_000), ('Kestrel Mountain', 10, 2_000_000_000),
           ('Osprey', 5, 1_000_000_000), ('Heron Hub', 8, 1_000_000_000)]


def main(out):
    now = int(time.time())
    chain = constants.net.rev_genesis_bytes()
    features = LNWALLET_FEATURES.for_node_announcement()
    fbytes = features.to_bytes((features.bit_length() + 7) // 8, 'big')
    sig = b'\x01' * 64

    def pub(seed):  # a valid point (stored messages are parsed, and points checked, on load)
        return ecc.ECPrivkey(hashlib.sha256(seed).digest()).get_public_key_bytes(compressed=True)

    if os.path.exists(out):
        os.remove(out)
    db = sqlite3.connect(out)
    for create in (channel_db.create_orphaned_channel, channel_db.create_meta, channel_db.create_channel_info,
                   channel_db.create_policy, channel_db.create_address, channel_db.create_node_info):
        db.execute(create)
    seq = [0]

    def channel(a, b, msat):
        seq[0] += 1
        scid = ShortChannelID.from_components(100 + seq[0], 1, 0)
        n1, n2 = sorted([a, b])
        raw = encode_msg('channel_announcement', node_signature_1=sig, node_signature_2=sig, bitcoin_signature_1=sig,
                         bitcoin_signature_2=sig, len=0, features=b'', chain_hash=chain, short_channel_id=scid,
                         node_id_1=n1, node_id_2=n2, bitcoin_key_1=n1, bitcoin_key_2=n2)
        db.execute('INSERT INTO channel_info VALUES (?, ?)', (bytes(scid), raw))
        for start in (n1, n2):
            direction = 0 if start == n1 else 1
            upd = encode_msg('channel_update', signature=sig, chain_hash=chain, short_channel_id=scid,
                             timestamp=now - 60, message_flags=b'\x01', channel_flags=bytes([direction]),
                             cltv_expiry_delta=40, htlc_minimum_msat=1000, fee_base_msat=1000,
                             fee_proportional_millionths=100, htlc_maximum_msat=msat)
            db.execute('INSERT INTO policy VALUES (?, ?)', (bytes(scid) + start, upd))

    for i, (alias, n, msat) in enumerate(ALIASES):
        node_id = pub(b'emu-harness node %d' % i)
        raw = encode_msg('node_announcement', signature=sig, flen=len(fbytes), features=fbytes, timestamp=now - 60,
                         node_id=node_id, rgb_color=b'\x00\x00\x00', alias=alias.encode('utf-8').ljust(32, b'\x00'),
                         addrlen=0, addresses=b'')
        db.execute('INSERT INTO node_info VALUES (?, ?)', (node_id, raw))
        db.execute('INSERT INTO address VALUES (?, ?, ?, ?)', (node_id, '203.0.113.%d' % (i + 10), 9735, now - 60))
        for j in range(n):
            channel(node_id, pub(b'emu-harness leaf %d %d' % (i, j)), msat)
    db.commit()
    db.close()
    print('gossip_db: nodes', len(ALIASES), 'channels', seq[0])


if __name__ == '__main__':
    main(sys.argv[1])
