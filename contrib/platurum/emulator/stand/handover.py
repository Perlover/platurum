"""Platurum (BR-459, plan v2 D3' + re-check E11, E12; BR-462 plan v2 D1, D8/F6): W1's hand-over from the stand's CLI
daemon to the app.

Run by stand.sh in a `--network none` container of the stand image, REF's tree at /ref, AFTER W1's CLI daemon has
stopped and its container is gone:

  rewrite <plain wallet> <out>
      each channel's stored peer address (per channel `peer_network_addresses`, lnchannel.py) 127.0.0.1:<port> →
      10.0.2.2:<port> (the emulator's name for the stand's loopback; a port of the stand's peers, PORTS);
      JSON-scoped, every channel; refuses an encrypted file, a channel without exactly one such address, or any other
      address left
  verify <encrypted wallet> <password> <peers JSON> <W1's node id> <out sha256 file>
      on a SCRATCH copy of the encrypted file (its sha256 compared with the file's before it is read): storage
      encrypted with the password and keystore encryption on (as the CLI `password --encrypt_file true` leaves it —
      E12); then check_channels against the stand's peers — [{'node': its node id, 'port': its Lightning port,
      'channels': its `list_channels`}] (B and Ф6's C1–C5). Writes the sha256 the app must receive (E11).

The stand never opens W1's network: everything here is REF's own storage code, offline.
"""
import hashlib
import json
import os
import shutil
import sys
import tempfile

PORTS = range(9735, 9741)           # B 9735, Ф6's C1–C5 9736–9740 (stand.sh)
OLD_HOST = '127.0.0.1'
NEW_HOST = '10.0.2.2'


class HandoverError(Exception):
    pass


def rewrite_db(db: dict) -> int:
    """the address rewrite on a plain wallet's JSON object; returns the number of channels rewritten"""
    chans = db.get('channels') or {}
    if not chans:
        raise HandoverError('the wallet holds no channel')
    n = 0
    for cid, ch in chans.items():
        addrs = ch.get('peer_network_addresses') or {}
        olds = [f'{OLD_HOST}:{p}' for p in PORTS if f'{OLD_HOST}:{p}' in addrs]
        if len(olds) != 1:
            raise HandoverError(f'channel {cid[:8]}: not exactly one stored stand address (has {sorted(addrs)})')
        new = NEW_HOST + olds[0][len(OLD_HOST):]
        addrs[new] = addrs.pop(olds[0])
        if set(addrs) != {new}:
            raise HandoverError(f'channel {cid[:8]}: other addresses left: {sorted(set(addrs) - {new})}')
        n += 1
    return n


def rewrite(src: str, dst: str) -> int:
    with open(src, 'rb') as f:
        raw = f.read()
    try:
        db = json.loads(raw)
    except ValueError:
        raise HandoverError('the CLI copy is not a plain JSON wallet (encrypted, or partial writes)')
    n = rewrite_db(db)
    with open(dst, 'w', encoding='utf-8') as f:
        json.dump(db, f)
    return n


def check_channels(chans: list, peers: list, w1_node: str):
    """chans: [(peer node id hex, address keys, local ctn, remote ctn)] read from W1's file; peers: the stand's peers,
    [{'node', 'port', 'channels': its `list_channels`}]. Raises unless W1 holds exactly one channel per peer — to THAT
    peer's node id (BR-462 F6: the node is compared, not assumed), stored at 10.0.2.2:<its port>, not behind it — and
    each peer holds exactly one channel, with W1."""
    if len(chans) != len(peers):
        raise HandoverError(f'W1 holds {len(chans)} channels, the stand made {len(peers)}')
    by_node = {p['node']: p for p in peers}
    if len(by_node) != len(peers):
        raise HandoverError('two peers of the stand share a node id')
    seen = set()
    for node, addrs, lctn, rctn in chans:
        p = by_node.get(node)
        if p is None:
            raise HandoverError(f'a channel of the handed file is with node {node[:10]}…, not a peer of the stand')
        if node in seen:
            raise HandoverError(f'two channels of the handed file with node {node[:10]}…')
        seen.add(node)
        want = f'{NEW_HOST}:{p["port"]}'
        if set(addrs) != {want}:
            raise HandoverError(f'the handed file stores node {node[:10]}… at {sorted(addrs)}, expected [{want!r}]')
        if len(p['channels']) != 1:
            raise HandoverError(f'peer {node[:10]}… holds {len(p["channels"])} channels, the stand made one')
        c = p['channels'][0]
        if c['remote_pubkey'] != w1_node:
            raise HandoverError(f'the channel of peer {node[:10]}… is not with W1')
        if (lctn, rctn) != (c['remote_ctn'], c['local_ctn']):
            raise HandoverError(f'the handed file is not at the state of peer {node[:10]}…: W1 ctn local/remote '
                                f'{lctn}/{rctn}, the peer remote/local {c["remote_ctn"]}/{c["local_ctn"]}')
    return True


def sha256_file(path: str) -> str:
    with open(path, 'rb') as f:
        return hashlib.sha256(f.read()).hexdigest()


def read_encrypted(path: str, password: str):
    """REF's storage on a scratch copy: [(peer, address keys, local ctn, remote ctn)], storage/keystore flags"""
    sys.path.insert(0, '/ref')
    from electrum import constants
    constants.BitcoinRegtest.set_as_network()
    from electrum.lnutil import LOCAL, REMOTE
    from electrum.simple_config import SimpleConfig
    from electrum.storage import WalletStorage
    from electrum.wallet import Wallet
    from electrum.wallet_db import WalletDB
    from electrum import util
    loop, stopping, thread = util.create_and_start_event_loop()   # the wallet's callbacks need REF's loop
    try:
        storage = WalletStorage(path)
        flags = {'storage_encrypted_with_password': storage.is_encrypted_with_user_pw()}
        storage.decrypt(password)
        db = WalletDB(storage.read(), storage=storage, upgrade=False)
        config = SimpleConfig({'regtest': True, 'offline': True, 'electrum_path': tempfile.mkdtemp()})
        wallet = Wallet(db, config=config)
        flags['keystore_encrypted'] = wallet.has_keystore_encryption()
        chans = [(c.node_id.hex(), list((c.storage.get('peer_network_addresses') or {}).keys()),
                  c.get_latest_ctn(LOCAL), c.get_latest_ctn(REMOTE)) for c in wallet.lnworker.channels.values()]
    finally:
        loop.call_soon_threadsafe(stopping.set_result, 1)
        thread.join(timeout=10)
    return chans, flags


def verify(enc: str, password: str, peers_json: str, w1_node: str, out_sha: str):
    want = sha256_file(enc)
    tmp = tempfile.mkdtemp()
    scratch = os.path.join(tmp, 'w1')
    shutil.copyfile(enc, scratch)
    if sha256_file(scratch) != want:
        raise HandoverError('the scratch copy differs from the handed file')
    chans, flags = read_encrypted(scratch, password)
    if not (flags['storage_encrypted_with_password'] and flags['keystore_encrypted']):
        raise HandoverError(f'W1 is not encrypted as the stand encrypts it: {flags}')
    with open(peers_json, encoding='utf-8') as f:
        peers = json.load(f)
    check_channels(chans, peers, w1_node)
    if sha256_file(enc) != want:
        raise HandoverError('the handed file changed while it was verified')
    with open(out_sha, 'w') as f:
        f.write(want + '\n')
    shutil.rmtree(tmp, ignore_errors=True)
    return want


def main(argv):
    try:
        if argv[0] == 'rewrite':
            print(f'handover: {rewrite(argv[1], argv[2])} channel(s) now at {NEW_HOST}')
        elif argv[0] == 'verify':
            print(f'handover: verified, sha256 {verify(*argv[1:6])[:12]}…')
        else:
            raise HandoverError(f'unknown command {argv[0]}')
    except HandoverError as e:
        print(f'handover: REFUSED: {e}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
