"""The stand as the runner sees it (inside the emulator container: bitcoind's RPC on the shared namespace's 127.0.0.1).
Expected values come from here — the stand's RPC and the files stand.sh wrote — never from the app."""
import base64
import json
import os
import urllib.request
from decimal import Decimal

RPC_URL = 'http://127.0.0.1:18443/'
RPC_AUTH = base64.b64encode(b'u:p').decode()


def rpc(method, *params, wallet=None, timeout=60):
    url = RPC_URL + (f'wallet/{wallet}' if wallet else '')
    body = json.dumps({'jsonrpc': '1.0', 'id': 'emutest', 'method': method, 'params': list(params)}).encode()
    req = urllib.request.Request(url, data=body, headers={'Authorization': 'Basic ' + RPC_AUTH,
                                                          'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        reply = json.load(r, parse_float=Decimal)
    if reply.get('error'):
        raise RuntimeError(f'bitcoind {method}: {reply["error"]}')
    return reply['result']


class Stand:
    def __init__(self, work: str):
        self.dir = os.path.join(work, 'stand')
        with open(os.path.join(self.dir, 'w1-addresses.json'), encoding='utf-8') as f:
            self.addresses = json.load(f)
        with open(os.path.join(self.dir, 'seed.txt'), encoding='utf-8') as f:
            self.seed_words = f.read().strip().strip('"').split()
        self.password = '135791'

    def file(self, name) -> bytes:
        with open(os.path.join(self.dir, name), 'rb') as f:
            return f.read()

    def w1_confirmed_btc(self):
        """the sum of W1's unspent outputs with at least one confirmation, as bitcoind's UTXO set says"""
        r = rpc('scantxoutset', 'start', [f'addr({a})' for a in self.addresses])
        height = rpc('getblockcount')
        total = Decimal(0)
        for u in r['unspents']:
            if u['height'] <= height:
                total += Decimal(str(u['amount']))
        return total
