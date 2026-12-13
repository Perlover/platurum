"""Peer B of the stand family Ф1 as the runner sees it (BR-459, plan v2 D4' + re-check E13): REF's Electrum daemon in
the stand, its JSON-RPC on the shared namespace's 127.0.0.1 (the port and credentials in stand/f1.json). The Lightning
oracle of S7–S9: B's request status, B's channel balance, B's `lnpay` — never a figure of the app.

Settled reads (D4'(d), E13). `get_balance`/`list_channels.local_balance` count an HTLC only once it is settled at the
oldest unrevoked ctn, while `local_unsettled_sent`/`remote_unsettled_sent` reach 0 already at `update_fulfill` — before
the balance moves. So both counters at 0 is necessary but not enough: the decisive signal is two reads `SETTLE_GAP`
apart with the same ctns (and the counters at 0). Until then nothing is compared; at the bound the oracle did not
answer (OracleTimeout → a check of kind `timeout`, never an assertion).
B's ctns never decrease across the session (D4'(f), V8): a lower read is a HarnessError (B rolled back or replaced).
"""
import base64
import json
import socket
import time
import urllib.error
import urllib.request

from .device import HarnessError

PR_PAID = 3          # electrum/invoices.py (REF): the request status «Paid»
SETTLE_GAP = 2.0     # seconds between the two reads that must agree
SETTLE_BOUND = 60.0


def _port_open(port: int, host='127.0.0.1') -> bool:
    try:
        with socket.create_connection((host, port), timeout=2):
            return True
    except OSError:
        return False


class OracleTimeout(HarnessError):
    """the oracle did not answer within its bound. A HarnessError (BR-462 F4): one escaping a scenario is that scenario's
    error, its results kept, never the run's"""


class Peer:
    def __init__(self, port: int, user: str, password: str, *, host='127.0.0.1', call=None, sleep=time.sleep,
                 clock=time.time, point=None):
        self.url = f'http://{host}:{port}/'
        self.auth = base64.b64encode(f'{user}:{password}'.encode()).decode()
        self._call = call or self._http
        self.sleep, self.clock = sleep, clock
        self.last_ctns = None          # (local, remote) of the last read: never lower afterwards
        # BR-462 (plan v2 D8): the channel this oracle reads, by its funding outpoint (the stand's Ф1 channel; S11 opens
        # more channels to B). None: the peer must hold exactly one channel (BR-459's rule)
        self.point = point
        self.n = 0

    def _http(self, method, params, timeout):
        self.n += 1
        body = json.dumps({'jsonrpc': '2.0', 'id': self.n, 'method': method, 'params': params}).encode()
        req = urllib.request.Request(self.url, data=body, headers={'Authorization': 'Basic ' + self.auth,
                                                                   'Content-Type': 'application/json'})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.load(r)

    def call(self, method, timeout=60, **params):
        try:
            reply = self._call(method, params, timeout)
        except (urllib.error.URLError, OSError, TimeoutError) as e:
            raise OracleTimeout(f'B {method}: {type(e).__name__}: {e}')
        if reply.get('error'):
            raise HarnessError(f'B {method}: {reply["error"].get("message")}')
        return reply['result']

    # --- the channel, settled ---
    def channel(self) -> dict:
        chans = self.call('list_channels')
        if self.point is None:
            if len(chans) != 1:
                raise HarnessError(f'B holds {len(chans)} channels, the stand made one')
            c = chans[0]
        else:
            at = [c for c in chans if c.get('channel_point') == self.point]
            if len(at) != 1:
                raise HarnessError(f'B holds {len(at)} channels at the stand\'s point (of {len(chans)})')
            c = at[0]
        ctns = (c['local_ctn'], c['remote_ctn'])
        if self.last_ctns is not None and (ctns[0] < self.last_ctns[0] or ctns[1] < self.last_ctns[1]):
            raise HarnessError(f'B\'s channel went back: ctns {self.last_ctns} → {ctns} (B rolled back or replaced)')
        self.last_ctns = ctns
        return c

    def settled(self, bound=SETTLE_BOUND) -> dict:
        """B's channel once nothing is in flight: counters at 0 and the same ctns on two reads SETTLE_GAP apart"""
        t0 = self.clock()
        prev = None
        while True:
            c = self.channel()
            quiet = c['local_unsettled_sent'] == 0 and c['remote_unsettled_sent'] == 0
            key = (c['local_ctn'], c['remote_ctn'])
            if quiet and prev == key:
                return c
            prev = key if quiet else None
            if self.clock() - t0 > bound:
                raise OracleTimeout(f'B\'s channel did not settle in {bound:.0f} s (last: unsettled '
                                    f'{c["local_unsettled_sent"]}/{c["remote_unsettled_sent"]}, ctns {key})')
            self.sleep(SETTLE_GAP)

    def balance_sat(self, bound=SETTLE_BOUND) -> int:
        """B's side of the channel in sat (msat // 1000, as list_channels gives it), read settled"""
        return int(self.settled(bound)['local_balance'])

    # --- requests, payments, peers ---
    def add_request(self, btc: str, memo: str) -> dict:
        return self.call('add_request', amount=btc, memo=memo, lightning=True)

    def request(self, key: str) -> dict:
        return self.call('get_request', request_id=key)

    def refuse_money_elsewhere(self):
        """BR-553 D11: a payment of B goes over its fullest channel with W1, so with money of B in a channel other than the
        stand's it would move another channel's state, and everything read of the stand's one (its ctns, `settled`) would
        look quiet for nothing. The channels the app opens (S11, S13, S15) are empty on B's side"""
        if self.point is None:
            return
        chans = self.call('list_channels')
        node = {c.get('remote_pubkey') for c in chans if c.get('channel_point') == self.point}
        rich = [c['channel_point'] for c in chans if c.get('channel_point') != self.point
                and c.get('remote_pubkey') in node and int(c.get('local_balance') or 0) > 0]
        if rich:
            raise HarnessError(f'B has money in {len(rich)} more channel(s) with W1 ({rich[0]}): its payment would not go '
                               'over the stand\'s channel')

    def lnpay(self, bolt11: str, timeout=90) -> dict:
        self.refuse_money_elsewhere()
        return self.call('lnpay', timeout=timeout, invoice=bolt11)

    # --- B opens a channel to the app (BR-553, S19, S20) ---
    def open_channel(self, node_id: str, btc: str, timeout=60) -> dict:
        """B opens a channel to a node it is connected with: {'point': its funding outpoint} or {'error': why not} — the
        app's refusal is an outcome of the scenario, not a failure of the harness"""
        try:
            return {'point': self.call('open_channel', timeout=timeout, connection_string=node_id, amount=btc), 'error': None}
        except HarnessError as e:
            return {'point': None, 'error': str(e)}

    def stop(self, port: int, bound=30.0) -> float:
        """Ф7 (S23, plan v2 Р4): the daemon stopped by its RPC `stop` (its container ends with it: there is no way back in
        this session); an answer cut by the stop is no failure. Then its silence is PROVED: its RPC and its Lightning
        port on 127.0.0.1 refuse within `bound` s, else a harness error. Returns the seconds"""
        t0 = self.clock()
        try:
            self.call('stop', timeout=20)
        except HarnessError:
            pass
        while self.clock() - t0 < bound:
            try:
                self._call('getinfo', {}, 5)
                rpc_up = True
            except (urllib.error.URLError, OSError, TimeoutError, ValueError):
                rpc_up = False
            if not rpc_up and not _port_open(port):
                return round(self.clock() - t0, 1)
            self.sleep(1.0)
        raise HarnessError(f'the peer still answers {bound:.0f} s after its `stop` (RPC or port {port})')

    def wait_gone(self, node_id: str, bound=90.0) -> float:
        """waits until `node_id` is no longer among B's peers (a device that rebooted leaves B a dead connection, and B
        refuses a second one from the same node until it notices); the seconds it took"""
        t0 = self.clock()
        while self.has_peer(node_id):
            if self.clock() - t0 > bound:
                raise HarnessError(f'B still holds the connection of before the reboot after {bound:.0f} s')
            self.sleep(2.0)
        return round(self.clock() - t0, 1)

    def peers(self) -> list:
        return self.call('list_peers')

    def has_peer(self, node_id: str) -> bool:
        return any(p.get('node_id') == node_id for p in self.peers())

    def wait_live(self, node_id: str, bound=90.0) -> dict:
        """the live gate (D4'(c)): W1 connected to B and the channel's peer_state GOOD, else HarnessError"""
        t0 = self.clock()
        while True:
            c = self.channel()
            if self.has_peer(node_id) and c.get('peer_state') == 'GOOD':
                return c
            if self.clock() - t0 > bound:
                raise HarnessError(f'the app does not hold a live channel with B after {bound:.0f} s '
                                   f'(W1 among B\'s peers: {self.has_peer(node_id)}, peer_state {c.get("peer_state")})')
            self.sleep(2.0)
