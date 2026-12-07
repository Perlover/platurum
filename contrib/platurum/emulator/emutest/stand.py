"""The stand as the runner sees it (inside the emulator container: bitcoind's RPC and B's on the shared namespace's
127.0.0.1). Expected values come from here — the stand's RPC, peer B and the files stand.sh wrote — never from the app.

Ф1 (BR-459, plan v2 D2, D3', re-check E11): `f1.json` names the channel W1–B, B's RPC, W1's node id as B reports it and
the sha256 of the verified hand-over file; `w1` is refused here if it is not that file.
Ф6 (BR-462, plan v2 D1): `f6.json` lists C1–C5 — each peer's node, RPC, its one channel and the revoked commitment the stand
took from it (hex, txid, the to_local output and its value as Ci's balance at the capture). The pinned decoder (D3) and
bitcoind's watch-only wallet `w1watch` (D7) answer on the shared namespace's loopback.
"""
import base64
import hashlib
import json
import os
import socket
import urllib.error
import urllib.request
from decimal import Decimal

from .device import HarnessError
from .peer import Peer
from .redact import load_seed

RPC_URL = 'http://127.0.0.1:18443/'
RPC_AUTH = base64.b64encode(b'u:p').decode()
SAT = Decimal(100_000_000)


class RpcError(RuntimeError):
    """bitcoind answered with an error (its code kept)"""

    def __init__(self, method, error):
        super().__init__(f'bitcoind {method}: {error}')
        self.code = (error or {}).get('code') if isinstance(error, dict) else None


def rpc(method, *params, wallet=None, timeout=60):
    url = RPC_URL + (f'wallet/{wallet}' if wallet else '')
    body = json.dumps({'jsonrpc': '1.0', 'id': 'emutest', 'method': method, 'params': list(params)}).encode()
    req = urllib.request.Request(url, data=body, headers={'Authorization': 'Basic ' + RPC_AUTH,
                                                          'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            reply = json.load(r, parse_float=Decimal)
    except urllib.error.HTTPError as e:              # bitcoind answers an RPC error with HTTP 404/500 and a JSON body
        reply = json.load(e, parse_float=Decimal)
    if reply.get('error'):
        raise RpcError(method, reply['error'])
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
        with open(os.path.join(self.dir, 'f6.json'), encoding='utf-8') as f:
            self.f6 = json.load(f)
        self.seed_words = load_seed(os.path.join(self.dir, 'seed.txt'))
        self.password = '135791'
        self.w1()                                   # E11: refused here if it is not the verified file
        r = self.f1['b_rpc']
        self.b = Peer(r['port'], r['user'], r['password'], point=self.f1['channel_point'])
        self.c = {e['i']: Peer(e['rpc']['port'], e['rpc']['user'], e['rpc']['password'], point=e['channel_point'])
                  for e in self.f6}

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

    def w1_floor_sat(self, rpc=rpc) -> int:
        """what bitcoind must hold for W1 right after the stand (BR-459 plan v1 D1, generalized by BR-462 plan v2 D6):
        the miner's payments to W1 (the funding, the top-up), less every channel the stand opened from W1 (Ф1's, Ф6's)
        and each funding transaction's fee — capacities from the stand's records, fees read from bitcoind"""
        paid = self.f1['funded_sat'] + self.f1.get('topup_sat', 0)
        opened = [(self.f1['channel_point'], self.f1['channel_sat'])] + [(e['channel_point'], e['capacity'])
                                                                         for e in self.f6]
        return paid - sum(cap + tx_fee_sat(point.split(':')[0], rpc=rpc) for point, cap in opened)

    # --- BR-462: the pinned decoder (plan v2 D3) and bitcoind's view of W1 (D7) ---
    def decode(self, data: bytes, timeout=30) -> dict:
        """a place file read by the decoder of the pinned tag (stand/backupdecode.py), never by REF's code"""
        req = urllib.request.Request(f'http://127.0.0.1:{self.f1["dec_port"]}/decode', data=bytes(data),
                                     headers={'Content-Type': 'application/octet-stream'})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.load(r)
        except (urllib.error.URLError, OSError) as e:
            raise HarnessError(f'the pinned decoder did not answer: {type(e).__name__}: {e}')

    @staticmethod
    def ismine(address: str, rpc=rpc) -> bool:
        return bool(rpc('getaddressinfo', address, wallet='w1watch')['ismine'])

    @staticmethod
    def w1_unspent(rpc=rpc) -> list:
        """W1's unspent outpoints (mempool included) as bitcoind's watch-only wallet sees them: ['txid:n', …]"""
        return sorted(f'{u["txid"]}:{u["vout"]}' for u in rpc('listunspent', 0, wallet='w1watch'))

    def ci_entry(self, i: int) -> dict:
        return next(e for e in self.f6 if e['i'] == i)

    def w1_daemon_alive(self) -> bool:
        return port_open(self.f1['w1_rpc_port'])

    def cli_dir_present(self) -> bool:
        return os.path.exists(os.path.join(self.dir, 'cli'))
