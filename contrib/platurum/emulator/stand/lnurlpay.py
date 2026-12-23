"""Platurum (BR-679, track emu-lnurl): the LNURL-pay service of the stand — a Lightning address (LUD-16) and an LNURL-pay
URL (LUD-06) over https, its invoices from the stand's CLN. Stdlib only.

Run by stand.sh in the stand image, in the emulator's network namespace (nothing published; the namespace has no outside
network), as `python3 -I /stand/lnurlpay.py <dir> <CLN's unix socket> <host> <port>`; the emulator reaches the namespace's
127.0.0.1 as 10.0.2.2. At its start it makes, by `openssl`, a CA of this run and the certificate of <host> signed by it:
<dir>/ca.pem is what S29 adds to the app's own list of CAs; the CA's key is deleted once the certificate is signed.
<dir>/state.json says {"ready": true} or {"error": why}.

  GET /.well-known/lnurlp/<name>   the payRequest: 1 000 … 200 000 sat, a comment of up to 64 characters, the text
                                   «xqz <name>»
  GET /cb/<name>?amount=&comment=  (after CALLBACK_DELAY_S, so that «Requesting an invoice…» stays on the screen) a CLN
                                   invoice, its description_hash of the metadata (LUD-06), and a successAction `message`
                                   «xqz ok <name>» (LUD-09)
The name says how the service behaves — nothing is kept between requests:
  p<digits>   an honest one: the invoice is for the amount asked for
  m<digits>   a wrong one: its invoice is for WRONG_TIMES times the amount asked for
  another     404
An amount outside the range, or none, is refused as LUD-06 says ({"status": "ERROR"}), without an invoice.
Every request is a line of <dir>/requests.jsonl, written before the answer goes out: {"step": "first"|"callback", "name",
"amount" and "comment" as received (null: not sent), "invoice": {"label", "msat"} or null}. The runner reads that file
(emutest/lnurlpay.py). No text here has a BIP39 word (a word of the run's seed on a screen is a verdict error).
"""
import json
import os
import re
import socket
import ssl
import subprocess
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MIN_MSAT, MAX_MSAT = 1_000_000, 200_000_000
COMMENT_ALLOWED = 64
WRONG_TIMES = 10
CALLBACK_DELAY_S = 3.0
NAME = re.compile(r'[pm][0-9]{1,20}')


def make_certificates(d: str, host: str):
    """a CA of this run (ca.pem) and the certificate of `host` it signed (server.pem, server.key); the CA's key deleted"""
    def openssl(*args):
        subprocess.run(['openssl', *args], cwd=d, check=True, capture_output=True, timeout=60)
    with open(os.path.join(d, 'server.ext'), 'w') as f:
        f.write(f'basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature\nextendedKeyUsage=serverAuth\n'
                f'subjectAltName=DNS:{host}\nsubjectKeyIdentifier=hash\nauthorityKeyIdentifier=keyid\n')
    ec = ('-newkey', 'ec', '-pkeyopt', 'ec_paramgen_curve:prime256v1', '-nodes')
    openssl('req', '-x509', *ec, '-keyout', 'ca.key', '-out', 'ca.pem', '-days', '2', '-subj', '/CN=pemu stand CA',
            '-addext', 'keyUsage=critical,keyCertSign')
    openssl('req', *ec, '-keyout', 'server.key', '-out', 'server.csr', '-subj', f'/CN={host}')
    openssl('x509', '-req', '-in', 'server.csr', '-CA', 'ca.pem', '-CAkey', 'ca.key', '-CAcreateserial', '-days', '2',
            '-extfile', 'server.ext', '-out', 'server.pem')
    os.remove(os.path.join(d, 'ca.key'))


def cln_call(path: str, method: str, params: dict) -> dict:
    """one JSON-RPC call over CLN's unix socket; RuntimeError with CLN's words on an error"""
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.settimeout(30)
        s.connect(path)
        s.sendall(json.dumps({'jsonrpc': '2.0', 'id': 1, 'method': method, 'params': params}).encode())
        buf = b''
        while True:
            chunk = s.recv(65536)
            if not chunk:
                raise RuntimeError(f'CLN {method}: the connection closed before a whole answer')
            buf += chunk
            try:
                reply = json.loads(buf.decode())
                break
            except ValueError:
                continue
    if reply.get('error'):
        raise RuntimeError(f'CLN {method}: {reply["error"].get("message")}')
    return reply['result']


class Service:
    def __init__(self, d: str, cln: str, host: str, delay: float = CALLBACK_DELAY_S):
        self.dir, self.cln, self.host, self.delay = d, cln, host, delay
        self.lock, self.n = threading.Lock(), 0

    def metadata(self, name: str) -> str:
        return json.dumps([['text/plain', f'xqz {name}'], ['text/identifier', f'{name}@{self.host}']])

    def record(self, **line):
        with self.lock, open(os.path.join(self.dir, 'requests.jsonl'), 'a', encoding='utf-8') as f:
            f.write(json.dumps(line) + '\n')

    def first(self, name: str) -> dict:
        self.record(step='first', name=name, amount=None, comment=None, invoice=None)
        return {'tag': 'payRequest', 'callback': f'https://{self.host}/cb/{name}', 'minSendable': MIN_MSAT,
                'maxSendable': MAX_MSAT, 'metadata': self.metadata(name), 'commentAllowed': COMMENT_ALLOWED}

    def callback(self, name: str, amount, comment) -> dict:
        time.sleep(self.delay)
        got = {'step': 'callback', 'name': name, 'amount': amount, 'comment': comment}
        if amount is None or not amount.isdigit() or not MIN_MSAT <= int(amount) <= MAX_MSAT:
            self.record(**got, invoice=None)
            return {'status': 'ERROR', 'reason': 'xqz range'}
        msat = int(amount) * (WRONG_TIMES if name[0] == 'm' else 1)
        with self.lock:
            self.n += 1
            label = f'{name}-{self.n}'
        try:
            pr = cln_call(self.cln, 'invoice', {'amount_msat': msat, 'label': label, 'description': self.metadata(name),
                                                'deschashonly': True})['bolt11']
        except (OSError, RuntimeError) as e:
            self.record(**got, invoice=None, error=f'{type(e).__name__}: {e}')
            return {'status': 'ERROR', 'reason': 'xqz cln'}
        self.record(**got, invoice={'label': label, 'msat': msat})
        return {'pr': pr, 'routes': [], 'successAction': {'tag': 'message', 'message': f'xqz ok {name}'}}

    def answer(self, target: str):
        """(HTTP status, body) of a GET of `target`"""
        u = urllib.parse.urlsplit(target)
        q = urllib.parse.parse_qs(u.query, keep_blank_values=True)
        where, _, name = u.path.rpartition('/')
        if NAME.fullmatch(name):
            if where == '/.well-known/lnurlp':
                return 200, self.first(name)
            if where == '/cb':
                return 200, self.callback(name, q.get('amount', [None])[0], q.get('comment', [None])[0])
        return 404, {'status': 'ERROR', 'reason': 'xqz none'}


def make_server(service: Service, port: int) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        timeout = 60

        def do_GET(self):
            status, body = service.answer(self.path)
            data = json.dumps(body).encode()
            self.send_response(status)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(os.path.join(service.dir, 'server.pem'), os.path.join(service.dir, 'server.key'))
    server = ThreadingHTTPServer(('127.0.0.1', port), Handler)
    server.daemon_threads = True
    # the handshake in the connection's own thread (its first read), never in the accept loop
    server.socket = ctx.wrap_socket(server.socket, server_side=True, do_handshake_on_connect=False)
    return server


def main(d, cln, host, port):
    def state(**s):
        with open(os.path.join(d, 'state.tmp'), 'w') as f:
            json.dump(s, f)
        os.replace(os.path.join(d, 'state.tmp'), os.path.join(d, 'state.json'))
    try:
        make_certificates(d, host)
        server = make_server(Service(d, cln, host), int(port))
    except (OSError, subprocess.SubprocessError, ssl.SSLError) as e:
        err = (getattr(e, 'stderr', None) or b'').decode(errors='replace').strip()[-300:]
        state(error=f'{type(e).__name__}: {e} {err}'.strip())
        return 1
    state(ready=True)
    server.serve_forever()


if __name__ == '__main__':
    sys.exit(main(*sys.argv[1:]))
