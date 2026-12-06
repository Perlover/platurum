"""Platurum (BR-459, plan v2 D3' + re-check E11, E12): W1's hand-over from the stand's CLI daemon to the app.

Run by stand.sh in a `--network none` container of the stand image, REF's tree at /ref, AFTER W1's CLI daemon has
stopped and its container is gone:

  rewrite <plain wallet> <out>
      the channel's stored peer address (per channel `peer_network_addresses`, lnchannel.py) 127.0.0.1:9735 →
      10.0.2.2:9735 (the emulator's name for the stand's loopback); JSON-scoped, every channel; refuses an encrypted
      file, a channel without that address, or any other address left
  verify <encrypted wallet> <password> <B's list_channels JSON> <W1's node id> <out sha256 file>
      on a SCRATCH copy of the encrypted file (its sha256 compared with the file's before it is read): storage
      encrypted with the password and keystore encryption on (as the CLI `password --encrypt_file true` leaves it —
      E12); one channel; its address keys exactly {10.0.2.2:9735}; its peer = B; W1's local/remote ctn = B's
      remote/local ctn (the file is not behind B). Writes the sha256 the app must receive (E11).

The stand never opens W1's network: everything here is REF's own storage code, offline.
"""
import hashlib
import json
import os
import shutil
import sys
import tempfile

OLD = '127.0.0.1:9735'
NEW = '10.0.2.2:9735'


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
        if OLD not in addrs:
            raise HandoverError(f'channel {cid[:8]}: no stored address {OLD} (has {sorted(addrs)})')
        addrs[NEW] = addrs.pop(OLD)
        if set(addrs) != {NEW}:
            raise HandoverError(f'channel {cid[:8]}: other addresses left: {sorted(set(addrs) - {NEW})}')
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


def check_channels(chans: list, b_channels: list, w1_node: str):
    """chans: [(peer node id hex, address keys, local ctn, remote ctn)] read from W1's file; b_channels: B's
    `list_channels`. Raises unless W1 holds one channel, to B, at 10.0.2.2:9735, not behind B."""
    if len(chans) != 1 or len(b_channels) != 1:
        raise HandoverError(f'expected one channel on each side, W1 has {len(chans)}, B has {len(b_channels)}')
    node, addrs, lctn, rctn = chans[0]
    b = b_channels[0]
    if set(addrs) != {NEW}:
        raise HandoverError(f'the handed file stores the peer at {sorted(addrs)}, expected [{NEW!r}]')
    if b['remote_pubkey'] != w1_node:
        raise HandoverError('B\'s channel is not with W1')
    if (lctn, rctn) != (b['remote_ctn'], b['local_ctn']):
        raise HandoverError(f'the handed file is not at B\'s state: W1 ctn local/remote {lctn}/{rctn}, '
                            f'B remote/local {b["remote_ctn"]}/{b["local_ctn"]}')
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


def verify(enc: str, password: str, b_json: str, w1_node: str, out_sha: str):
    want = sha256_file(enc)
    tmp = tempfile.mkdtemp()
    scratch = os.path.join(tmp, 'w1')
    shutil.copyfile(enc, scratch)
    if sha256_file(scratch) != want:
        raise HandoverError('the scratch copy differs from the handed file')
    chans, flags = read_encrypted(scratch, password)
    if not (flags['storage_encrypted_with_password'] and flags['keystore_encrypted']):
        raise HandoverError(f'W1 is not encrypted as the stand encrypts it: {flags}')
    with open(b_json, encoding='utf-8') as f:
        b_channels = json.load(f)
    check_channels(chans, b_channels, w1_node)
    if sha256_file(enc) != want:
        raise HandoverError('the handed file changed while it was verified')
    with open(out_sha, 'w') as f:
        f.write(want + '\n')
    shutil.rmtree(tmp, ignore_errors=True)
    return want


def main(argv):
    try:
        if argv[0] == 'rewrite':
            print(f'handover: {rewrite(argv[1], argv[2])} channel(s) now at {NEW}')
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
