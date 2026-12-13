"""Platurum (BR-462, plan v2 D3 + check E7): the channel-backup decoder PINNED to a good tag — the oracle of S10/S11.

The critic (§3.3): the app's own reader at REF (`read_channel_backup_place`) uses the same key function as the writer, so a
regression that changes both (BR-258: a key from the xpub) stays green when the file is read with REF's code. This
decoder runs the code of the tag `v1.0.3` (commit 489e9e5ff433…, exported by entry.sh with `git archive` to <work>/good, mounted at /good) —
never REF's: its container mounts no /ref, and /good is the first entry of sys.path (`hello` answers where `electrum`
was loaded from; the stand refuses anything outside /good).

Run by stand.sh in the stand image, in the emulator's network namespace (nothing published; the namespace has no outside
network), as `python3 -I /stand/backupdecode.py serve <tree> <seed file> <port>`:
  GET  /hello   {'origin': <electrum's __file__>, 'tpub': W1's account xpub at m/0' in the testnet `tpub` form}
  POST /decode  the bytes of a place file → {'kind': 'keyed'|'legacy'|'unreadable'|'newer', 'ids': [channel ids hex],
                'seq': n, 'node': hex|None, 'xpub_opens': bool,
                'states': [{'id', 'ctn', 'kind', 'txid'}]} (BR-553: the state records, BR-267; never their secrets;
                track emu-restore: `txid` of a clean record's commitment — sha256d of its bytes, the unsigned commitment
                in the legacy form, read without parsing; None for another kind),
                'delays': {channel id hex: remote_delay} (track emu-restore: the CSV of our to_local)
`ids` are opened with the key v1.0.3 derives from the seed (lnutil.channel_backup_key_from_xprv of the keystore's master
private key); `xpub_opens` is v1.0.3's LEGACY decrypt with the xpub (crypto.pw_decode_with_version_and_mac) — it tries
the legacy format only: a keyed file whose key comes from the xpub is caught by `ids` (it does not open with the secret).
The seed and every key stay inside this process: no answer carries them.
"""
import hashlib
import json
import os
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer

MAX_BYTES = 1024 * 1024


def commitment_txid(record):
    """the txid of a clean record's commitment: sha256d of its bytes, reversed (the legacy serialization — no witness —
    is what a txid hashes); None for a record without a commitment"""
    c = getattr(record, 'commitment', None)
    if not c:
        return None
    return hashlib.sha256(hashlib.sha256(bytes(c)).digest()).digest()[::-1].hex()


class Decoder:
    def __init__(self, tree: str, seed: str):
        sys.path.insert(0, tree)
        from electrum import constants
        constants.BitcoinRegtest.set_as_network()
        import electrum
        from electrum import keystore, lnutil
        from electrum.bip32 import BIP32Node
        self.origin = os.path.abspath(electrum.__file__)
        self.lnutil = lnutil
        ks = keystore.from_seed(seed, passphrase='')
        self.xpub = ks.get_master_public_key()
        self.key = lnutil.channel_backup_key_from_xprv(ks.get_master_private_key(None))
        self.tpub = BIP32Node.from_xkey(self.xpub)._replace(xtype='standard').to_xpub()

    def hello(self) -> dict:
        return {'origin': self.origin, 'tpub': self.tpub}

    def decode(self, data: bytes) -> dict:
        L = self.lnutil
        out = {'kind': 'unreadable', 'ids': [], 'seq': None, 'node': None, 'xpub_opens': False, 'states': [], 'delays': {}}
        try:
            text = bytes(data).decode('utf-8').strip()
            body = L.channel_backup_body(text)
        except Exception:
            return out
        try:
            L.ImportedChannelBackupStorage.decrypt_encrypted_str(text, password=self.xpub)
            out['xpub_opens'] = True
        except Exception:
            pass
        if not L.is_keyed_channel_backup_body(body):
            out['kind'] = 'legacy'
            return out
        try:
            pkg = L.decrypt_channel_backup_package_with_tail(body, self.key)
        except L.ChannelBackupPackageError:
            out['kind'] = 'newer'
            return out
        except Exception:
            return out
        ids = []
        for record in pkg.records:
            cb = L.ImportedChannelBackupStorage.from_bytes(record)
            ids.append(cb.channel_id().hex())
            out['delays'][cb.channel_id().hex()] = int(cb.remote_delay)
        for raw in pkg.states:
            r = L.ChannelStateRecord.from_bytes(raw)
            out['states'].append({'id': r.channel_id.hex(), 'ctn': r.ctn, 'kind': r.kind, 'txid': commitment_txid(r)})
        out.update(kind='keyed', ids=sorted(ids), seq=pkg.seq, node=pkg.node.hex() if pkg.node else None)
        return out


def serve(tree: str, seed_file: str, port: int):
    with open(seed_file, encoding='utf-8') as f:
        seed = json.load(f)
    dec = Decoder(tree, seed)
    del seed

    class Handler(BaseHTTPRequestHandler):
        def _answer(self, obj, code=200):
            body = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path == '/hello':
                self._answer(dec.hello())
            else:
                self._answer({'error': 'unknown'}, 404)

        def do_POST(self):
            n = int(self.headers.get('Content-Length') or 0)
            if self.path != '/decode' or n > MAX_BYTES:
                self._answer({'error': 'refused'}, 400)
                return
            self._answer(dec.decode(self.rfile.read(n)))

        def log_message(self, *args):    # no request log (nothing of a file is printed)
            pass

    print(f'backupdecode: serving on 127.0.0.1:{port}, electrum from {dec.origin}', flush=True)
    HTTPServer(('127.0.0.1', port), Handler).serve_forever()


if __name__ == '__main__':
    if sys.argv[1] == 'serve':
        serve(sys.argv[2], sys.argv[3], int(sys.argv[4]))
    else:
        sys.exit(f'unknown command {sys.argv[1]}')
