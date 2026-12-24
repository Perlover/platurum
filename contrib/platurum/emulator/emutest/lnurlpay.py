"""The stand's LNURL-pay service as the runner and the app see it (BR-679, track emu-lnurl; stand/lnurlpay.py is the
service): what it was asked, the device's name for it, the app's trust in its certificate, and the link to CLN the runner
can hold.

Expected values come from the service's own record of its requests (`<work>/stand/lnurl/requests.jsonl`) and from CLN's
`listinvoices` — never from the app.
"""
import json
import os
import socket
import threading
import time

from .cln import msat
from .device import APP_DIR, HarnessError

UP_BOUND = 60.0
HOSTS = '/system/etc/hosts'
OUR_HOSTS = '/data/local/tmp/pemu-hosts'


# --- the service ---
class Service:
    """the service's side: is it up, whom it serves, what it was asked"""

    def __init__(self, stand_dir: str, *, sleep=time.sleep, clock=time.time):
        path = os.path.join(stand_dir, 'lnurl.json')
        if not os.path.exists(path):
            raise HarnessError('the stand wrote no lnurl.json (a stand of before BR-679)')
        with open(path, encoding='utf-8') as f:
            self.info = json.load(f)
        if self.info.get('error'):
            raise HarnessError(f'the LNURL-pay service is not in the stand: {self.info["error"]}')
        self.dir = os.path.join(stand_dir, 'lnurl')
        self.host = self.info['host']
        self.sleep, self.clock = sleep, clock

    def wait_up(self, bound=UP_BOUND):
        t0 = self.clock()
        while self.clock() - t0 < bound:
            try:
                with open(os.path.join(self.dir, 'state.json'), encoding='utf-8') as f:
                    state = json.load(f)
            except (OSError, ValueError):
                self.sleep(1.0)
                continue
            if state.get('ready'):
                return
            raise HarnessError(f'the LNURL-pay service did not start: {state.get("error")}')
        raise HarnessError(f'the LNURL-pay service said nothing within {bound:.0f} s')

    def ca(self) -> bytes:
        with open(os.path.join(self.dir, 'ca.pem'), 'rb') as f:
            return f.read()

    def address(self, name: str) -> str:
        return f'{name}@{self.host}'

    def lnurl(self, name: str) -> str:
        return encode_lnurl(f'https://{self.host}/.well-known/lnurlp/{name}')

    def callbacks(self, name: str) -> list:
        """the requests for an invoice made in `name`'s callback, in order: [{'amount', 'comment', 'invoice', …}]"""
        try:
            with open(os.path.join(self.dir, 'requests.jsonl'), encoding='utf-8') as f:
                lines = [json.loads(x) for x in f.read().split('\n')[:-1]]     # (a line not finished yet is no line)
        except FileNotFoundError:
            return []
        return [x for x in lines if x['name'] == name and x['step'] == 'callback']


def invoices(cln, name: str) -> list:
    """CLN's invoices the service made for `name`: [(status, amount_received_msat or None)]"""
    return [(i.get('status'), msat(i.get('amount_received_msat'))) for i in cln.call('listinvoices').get('invoices', [])
            if str(i.get('label')).startswith(name + '-')]


_BECH32 = 'qpzry9x8gf2tvdw0s3jn54khce6mua7l'


def encode_lnurl(url: str) -> str:
    """LUD-01: the URL's bytes in bech32 (BIP173, no length limit) with the prefix «lnurl» — the harness's own encoder: the
    code a service prints is a stimulus, not a thing the app under test should make"""
    def polymod(values):
        chk = 1
        for v in values:
            top = chk >> 25
            chk = (chk & 0x1ffffff) << 5 ^ v
            for i, g in enumerate((0x3b6a57b2, 0x26508e6d, 0x1ea119fa, 0x3d4233dd, 0x2a1462b3)):
                chk ^= g if (top >> i) & 1 else 0
        return chk
    bits = ''.join(f'{b:08b}' for b in url.encode())
    bits += '0' * (-len(bits) % 5)
    data = [int(bits[i:i + 5], 2) for i in range(0, len(bits), 5)]
    hrp = 'lnurl'
    head = [ord(c) >> 5 for c in hrp] + [0] + [ord(c) & 31 for c in hrp]
    pm = polymod(head + data + [0] * 6) ^ 1
    return hrp + '1' + ''.join(_BECH32[d] for d in data + [(pm >> 5 * (5 - i)) & 31 for i in range(6)])


# --- the device: the service's name, the app's trust ---
def with_ca(bundle: bytes, ca: bytes) -> bytes:
    """the app's list of CAs with the run's one at its end, once"""
    return bundle if ca in bundle else bundle.rstrip(b'\n') + b'\n\n' + ca


def without_ca(bundle: bytes, ca: bytes) -> bytes:
    return bundle.replace(b'\n' + ca, b'') if ca in bundle else bundle


def shipped_list(ctx, service: Service, bundle_path: str) -> bytes:
    """the app's list of CAs as it was shipped (without the run's CA an earlier run may have left): what `unreach` puts back.
    Changes nothing"""
    path = f'{APP_DIR}/{bundle_path}'
    shipped = ctx.dev.get(path)
    if not shipped or b'BEGIN CERTIFICATE' not in shipped:
        raise HarnessError(f'no list of CAs at {path} in the app')
    return without_ca(shipped, service.ca())


def reach(ctx, service: Service, bundle_path: str, shipped: bytes):
    """the device's hosts file with the service's name for 10.0.2.2 (a bind mount over the read-only one, by the image's
    `su`: adbd stays as it is, so the session's `adb logcat` lives on), and the run's CA in the app's list `bundle_path`
    (read by the app at each request, so no start is needed). It may fail half-way: `unreach` is owed from its first line on"""
    dev = ctx.dev
    if service.host not in dev.shell(f'cat {HOSTS}', check=False):
        body = f'127.0.0.1 localhost\n::1 ip6-localhost\n10.0.2.2 {service.host}\n'
        dev.shell(f'su 0 rm -f {OUR_HOSTS}', check=False)       # (an earlier run's: relabelled, the shell cannot write it)
        dev.adb('shell', '-T', f'cat > {OUR_HOSTS}', data=body.encode())
        dev.shell(f'su 0 chmod 644 {OUR_HOSTS}; su 0 chcon u:object_r:system_file:s0 {OUR_HOSTS}; '
                  f'su 0 mount -o bind {OUR_HOSTS} {HOSTS}', check=False)
    seen = dev.shell(f'ping -c 1 -W 1 {service.host}', check=False).split('\n')[0]
    if '(10.0.2.2)' not in seen:
        raise HarnessError(f'the device does not find {service.host} at 10.0.2.2: {seen[:200]!r}')
    dev.put(f'{APP_DIR}/{bundle_path}', with_ca(shipped, service.ca()))


def unreach(ctx, service: Service, bundle_path: str, shipped: bytes) -> list:
    """the app's list of CAs as shipped and the device's own hosts file put back, each tried whatever became of the other,
    then read again. What is NOT back, in words; []: everything is"""
    left, path = [], f'{APP_DIR}/{bundle_path}'
    try:
        ctx.dev.put(path, shipped)
        if ctx.dev.get(path) != shipped:
            left.append('the app\'s list of CAs is not the shipped one')
    except Exception as e:
        left.append(f'the app\'s list of CAs: {type(e).__name__}: {e}')
    try:
        ctx.dev.shell(f'su 0 umount {HOSTS}', check=False)
        hosts = ctx.dev.shell(f'cat {HOSTS}', check=False)
        if service.host in hosts or 'localhost' not in hosts:
            left.append(f'the device\'s hosts file is not its own: {hosts[:200]!r}')
    except Exception as e:
        left.append(f'the device\'s hosts file: {type(e).__name__}: {e}')
    return left


# --- the link between the app and CLN ---
class Link:
    """a TCP relay the app's Lightning connection to CLN goes through (the app: 10.0.2.2:<port>). While it is held no byte
    passes either way: a payment the app sends stays on its way — CLN holds an unpaid invoice — for as long as the
    scenario looks at the page. It lives for the whole session: the app keeps its address for the channel"""

    def __init__(self, to_port: int, port: int):
        self.to_port, self.passing = to_port, threading.Event()
        self.passing.set()
        self.sock = socket.create_server(('127.0.0.1', port))
        self.port = self.sock.getsockname()[1]
        threading.Thread(target=self._accept, daemon=True).start()

    def hold(self):
        self.passing.clear()

    def release(self):
        self.passing.set()

    def _accept(self):
        while True:
            try:
                a, _ = self.sock.accept()
            except OSError:
                return
            try:
                b = socket.create_connection(('127.0.0.1', self.to_port), timeout=10)
                b.settimeout(None)
            except OSError:
                a.close()
                continue
            for x, y in ((a, b), (b, a)):
                threading.Thread(target=self._pump, args=(x, y), daemon=True).start()

    def _pump(self, src, dst):
        try:
            while True:
                data = src.recv(65536)
                self.passing.wait()
                if not data:
                    break
                dst.sendall(data)
        except OSError:
            pass
        for s in (src, dst):
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def close(self):
        self.release()
        self.sock.close()
