"""CLN of the stand as the runner sees it (BR-632, track emu-offer): the recipient of S25's BOLT12 offers and the oracle of
what it was paid. stand.sh starts it in the emulator's namespace (lightning 127.0.0.1:9750, the app: 10.0.2.2:9750) and
writes `cln.json` (the image, the port, or why it did not start); its JSON-RPC is the unix socket
`<work>/stand/cln/regtest/lightning-rpc` (the same tmpfs the stand mounts). Expected values come from here — CLN's own
`listinvoices` — never from the app.
"""
import json
import os
import socket
import time

from .device import HarnessError

RPC_PATH = os.path.join('cln', 'regtest', 'lightning-rpc')
LOG_PATH = os.path.join('cln', 'log')
UP_BOUND = 120.0


class Cln:
    def __init__(self, stand_dir: str, *, sleep=time.sleep, clock=time.time):
        path = os.path.join(stand_dir, 'cln.json')
        if not os.path.exists(path):
            raise HarnessError('the stand wrote no cln.json (a stand of before BR-632)')
        with open(path, encoding='utf-8') as f:
            self.info = json.load(f)
        if self.info.get('error'):
            raise HarnessError(f'CLN is not in the stand: {self.info["error"]}')
        self.dir = stand_dir
        self.port = int(self.info['port'])
        self.sleep, self.clock = sleep, clock
        self.n = 0
        self.node = None

    # --- the RPC ---
    def call(self, method: str, timeout=60.0, **params):
        self.n += 1
        req = json.dumps({'jsonrpc': '2.0', 'id': self.n, 'method': method, 'params': params}).encode()
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
                s.settimeout(timeout)
                s.connect(os.path.join(self.dir, RPC_PATH))
                s.sendall(req)
                buf, dec = b'', json.JSONDecoder()
                while True:
                    chunk = s.recv(65536)
                    if not chunk:
                        raise HarnessError(f'CLN {method}: the connection closed before a whole answer')
                    buf += chunk
                    try:
                        reply, _end = dec.raw_decode(buf.decode('utf-8').lstrip())
                        break
                    except (ValueError, UnicodeDecodeError):
                        continue
        except (OSError, socket.timeout) as e:
            raise HarnessError(f'CLN {method}: {type(e).__name__}: {e}')
        if reply.get('error'):
            raise HarnessError(f'CLN {method}: {reply["error"].get("message")}')
        return reply['result']

    def wait_up(self, bound=UP_BOUND) -> dict:
        """CLN answers `getinfo` (its node id kept), else a harness error after `bound` s"""
        t0, last = self.clock(), None
        while self.clock() - t0 < bound:
            try:
                info = self.call('getinfo', timeout=10)
                self.node = info['id']
                return info
            except HarnessError as e:
                last = e
            self.sleep(2.0)
        raise HarnessError(f'CLN did not answer within {bound:.0f} s ({last})')

    def connect_string(self) -> str:
        """what a person types into the app's opening window"""
        return f'{self.node}@10.0.2.2:{self.port}'

    # --- the channel with the app ---
    def channels_with(self, node_id: str) -> list:
        return self.call('listpeerchannels', id=node_id).get('channels', [])

    def connected(self, node_id: str) -> bool:
        return any(p.get('connected') for p in self.call('listpeers', id=node_id).get('peers', []))

    def normal_channel(self, node_id: str):
        """the channel with `node_id` CLN calls CHANNELD_NORMAL, or None"""
        return next((c for c in self.channels_with(node_id) if c.get('state') == 'CHANNELD_NORMAL'), None)

    # --- offers and what CLN was paid ---
    def offer(self, amount: str, description: str) -> dict:
        """a new offer: {'offer_id', 'bolt12', …} (CLN's `offer`); `amount` as CLN takes it ('10000000msat', 'any')"""
        got = self.call('offer', amount=amount, description=description)
        if not got.get('bolt12') or not got.get('offer_id'):
            raise HarnessError(f'CLN made no offer: {sorted(got)}')
        return got

    def invoices_of(self, offer_id: str) -> list:
        """CLN's invoices of one offer: [(status, amount_received_msat or None)], in CLN's order"""
        return [(i.get('status'), msat(i.get('amount_received_msat')))
                for i in self.call('listinvoices', offer_id=offer_id).get('invoices', [])]

    def log_tail(self, lines=300) -> str:
        try:
            with open(os.path.join(self.dir, LOG_PATH), encoding='utf-8', errors='replace') as f:
                return ''.join(f.readlines()[-lines:])
        except OSError as e:
            return f'(no CLN log: {e})'


def msat(v):
    """CLN's msat field: an integer, or (older CLN) a string ending in «msat»; None stays None"""
    if v is None:
        return None
    if isinstance(v, str):
        return int(v[:-4]) if v.endswith('msat') else int(v)
    return int(v)
