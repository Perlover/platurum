"""The stand as the runner sees it (inside the emulator container: bitcoind's RPC and B's on the shared namespace's
127.0.0.1). Expected values come from here — the stand's RPC, peer B and the files stand.sh wrote — never from the app.

Ф1 (BR-459, plan v2 D2, D3', re-check E11): `f1.json` names the channel W1–B, B's RPC, W1's node id as B reports it and
the sha256 of the verified hand-over file; `w1` is refused here if it is not that file.
"""
import base64
import hashlib
import json
import os
import socket
import urllib.request
from decimal import Decimal

from .device import HarnessError
from .peer import Peer
from .redact import load_seed

RPC_URL = 'http://127.0.0.1:18443/'
RPC_AUTH = base64.b64encode(b'u:p').decode()
SAT = Decimal(100_000_000)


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


def btc_to_sat(btc) -> int:
    return int((Decimal(str(btc)) * SAT).to_integral_value())


def tx_fee_sat(txid: str, rpc=rpc) -> int:
    """a transaction's fee as bitcoind reads it: the sum of its prevouts minus its outputs (txindex is on)"""
    tx = rpc('getrawtransaction', txid, True)
    ins = sum(btc_to_sat(rpc('getrawtransaction', i['txid'], True)['vout'][i['vout']]['value']) for i in tx['vin'])
    outs = sum(btc_to_sat(o['value']) for o in tx['vout'])
    return ins - outs


def port_open(port: int, host='127.0.0.1') -> bool:
    try:
        with socket.create_connection((host, port), timeout=2):
            return True
    except OSError:
        return False


class Stand:
    def __init__(self, work: str):
        self.dir = os.path.join(work, 'stand')
        with open(os.path.join(self.dir, 'w1-addresses.json'), encoding='utf-8') as f:
            self.addresses = json.load(f)
        with open(os.path.join(self.dir, 'w1-change.json'), encoding='utf-8') as f:
            self.change_addresses = json.load(f)
        with open(os.path.join(self.dir, 'f1.json'), encoding='utf-8') as f:
            self.f1 = json.load(f)
        self.seed_words = load_seed(os.path.join(self.dir, 'seed.txt'))
        self.password = '135791'
        self.w1()                                   # E11: refused here if it is not the verified file
        r = self.f1['b_rpc']
        self.b = Peer(r['port'], r['user'], r['password'])

    def file(self, name) -> bytes:
        with open(os.path.join(self.dir, name), 'rb') as f:
            return f.read()

    def w1(self) -> bytes:
        """W1's file as the hand-over verified it (its sha256 in f1.json), else HarnessError (re-check E11)"""
        data = self.file('w1')
        if hashlib.sha256(data).hexdigest() != self.f1['w1_sha256']:
            raise HarnessError('stand/w1 is not the file the hand-over verified (sha256 differs from f1.json)')
        return data

    def all_addresses(self) -> list:
        return list(self.addresses) + list(self.change_addresses)

    def w1_confirmed_btc(self):
        """the sum of W1's unspent outputs with at least one confirmation (receiving and change addresses), as
        bitcoind's UTXO set says"""
        r = rpc('scantxoutset', 'start', [f'addr({a})' for a in self.all_addresses()])
        height = rpc('getblockcount')
        total = Decimal(0)
        for u in r['unspents']:
            if u['height'] <= height:
                total += Decimal(str(u['amount']))
        return total

    def w1_floor_sat(self) -> int:
        """what bitcoind must hold for W1 right after the stand (plan v1 D1): the funding, less the channel and the
        funding transaction's fee — the fee read from bitcoind"""
        txid = self.f1['channel_point'].split(':')[0]
        return self.f1['funded_sat'] - self.f1['channel_sat'] - tx_fee_sat(txid)

    def w1_daemon_alive(self) -> bool:
        return port_open(self.f1['w1_rpc_port'])

    def cli_dir_present(self) -> bool:
        return os.path.exists(os.path.join(self.dir, 'cli'))
