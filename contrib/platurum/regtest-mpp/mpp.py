"""Platurum (BR-290): the regtest MPP stand — does a payment split into parts reach a receiver whose inbound is spread
over several channels, and what does each sender do with it. It CHECKS the receive rule (M), it does not set it.

Topology (one internal Docker network, nothing published, every container by the image ID pinned in images.env):

    sender S ──(5 000 000 sat)──► P1 ──(private, inbound ≈ 600 000)──┐
             ──(5 000 000 sat)──► P2 ──(private, inbound ≈ 508 000)──┼──► R  (the tree's Electrum daemon: the wallet
             ──(5 000 000 sat)──► P3 ──(private, inbound ≈ 236 000)──┘       under test, through rx.py)

    P1–P3   three different LND nodes; each opens a PRIVATE channel to R pushing 20 000 sat (so R can later pay the
            received amount back over the same channel and the inbound returns to its first shape: `restore`)
    S       in turn: LND (`lncli payinvoice`, `--amt` for an invoice without amount), CLN (`xpay`, `amount_msat`), the
            tree's Electrum (`lnpay`; it cannot pay an invoice without amount from the command line: n/a)

For every sender and every case: R's inbound restored and READ (rows of the «Can receive» window), an invoice made by
R (`add_request`), decoded by R's own parser (basic_mpp, route hints), paid by the sender, and the outcome read on BOTH
sides: the sender's own result (its error text when it fails) and R's request status; what each channel took is R's
balance change. results.json carries everything; table.md is the table.

usage: python3 -I -B mpp.py --run <id> --work <dir> --tree <tree dir> --label <what the tree is> --out <evidence dir>
       [--senders lnd,cln,electrum] [--cases 600000,900000,1200000,M,1340000,any:900000,any:1200000]
A case: an amount in sat, `M` (the stand's own M of the inbound read just before), or `any:<sat>` (an invoice WITHOUT
amount paid with <sat>), or `lnurlw:<sat|mid|M>` (BR-541: the invoice R makes as its LNURL-withdraw dialog does —
`stand_lnurlw`, the product's own qerequestdetails.lnurl_withdraw_invoice — for <sat>, for the middle of X and the
stand's M, or for M; the sender plays the service that pays it). For an `lnurlw:` row the stand also checks the rule
the product must keep (one source for M and for the hints, BR-290): the invoice's hints name every peer whose channel
takes at least MIN_PART_SAT — a miss is exit 4."""
import argparse
import json
import os
import signal
import subprocess
import sys
import time
from decimal import Decimal

HERE = os.path.dirname(os.path.abspath(__file__))
MIN_PART_SAT = 10_000          # the owner's rule M (BR-290, 08.12 ~11:25/11:40): channels taking at least this count
M_SHARE = Decimal('0.78')      # … and 78 % of their sum (the owner's word of 09.12 ~18:55)
PEERS = ('p1', 'p2', 'p3')
TARGET_SAT = {'p1': 600_000, 'p2': 508_000, 'p3': 236_000}   # the owner's shape (BR-290, 08.12 ~10:50)
PUSH_SAT = 20_000
S_CHAN_SAT = 5_000_000
LND_ARGS = ['--network', 'regtest']


class StandError(Exception):
    pass


def _term(signum, frame):
    raise SystemExit(128 + signum)


class Stand:
    def __init__(self, a):
        self.a = a
        self.run = a.run
        self.net = f'prmpp-{a.run}'
        self.label = f'platurum.mpp.run={a.run}'
        self.work = a.work
        self.out = a.out
        self.images = {}
        with open(os.path.join(HERE, '..', 'emulator', 'images.env')) as f:
            for line in f:
                if '=' in line and not line.startswith('#'):
                    k, v = line.strip().split('=', 1)
                    self.images[k] = v
        with open(os.path.join(HERE, 'images.env')) as f:
            for line in f:
                if '=' in line and not line.startswith('#'):
                    k, v = line.strip().split('=', 1)
                    self.images[k] = v
        self.ip = {}
        self.node = {}
        self.log_lines = []

    # --- plumbing ---------------------------------------------------------------------------------------------------
    def say(self, *msg):
        line = f'[{time.strftime("%H:%M:%S")}] mpp: ' + ' '.join(str(m) for m in msg)
        print(line, flush=True)
        self.log_lines.append(line)

    def docker(self, *args, timeout=180, check=True, input=None):
        p = subprocess.run(['docker', *args], capture_output=True, text=True, timeout=timeout, input=input)
        if check and p.returncode != 0:
            raise StandError(f'docker {" ".join(args[:4])}…: exit {p.returncode}: {(p.stderr or p.stdout).strip()[-800:]}')
        return p

    def name(self, short):
        return f'prmpp-{self.run}-{short}'

    def common(self, short):
        return ['--network', self.net, '--network-alias', short, '--name', self.name(short),
                '--user', f'{os.getuid()}:{os.getgid()}', '--cap-drop', 'ALL', '--security-opt', 'no-new-privileges',
                '--memory', '2g', '--pids-limit', '1024', '-e', 'HOME=/tmp', '-e', 'PYTHONDONTWRITEBYTECODE=1',
                '--label', self.label, '-v', f'{self.work}:/work']

    def start(self, short, image_key, *cmd, entrypoint=None, extra=()):
        os.makedirs(os.path.join(self.work, short), exist_ok=True)
        args = ['run', '-d', *self.common(short), *extra]
        if entrypoint:
            args += ['--entrypoint', entrypoint]
        self.docker(*args, self.images[image_key], *cmd)
        insp = self.docker('inspect', '-f', '{{json .NetworkSettings.Networks}}', self.name(short))
        self.ip[short] = json.loads(insp.stdout)[self.net]['IPAddress']

    def wait(self, what, fn, tries=60, delay=2, mine=False):
        last = None
        for _ in range(tries):
            try:
                if fn():
                    return
            except (StandError, ValueError, KeyError, json.JSONDecodeError, subprocess.TimeoutExpired) as e:
                last = e
            if mine:
                self.mine(1)
            time.sleep(delay)
        raise StandError(f'{what}: not reached{f" (last error: {last})" if last else ""}')

    # bitcoind
    def btc(self, *args, timeout=60):
        return self.docker('exec', self.name('btc'), 'bitcoin-cli', '-regtest', '-datadir=/work/btc', '-rpcuser=u',
                           '-rpcpassword=p', *args, timeout=timeout).stdout.strip()

    def mine(self, n):
        self.btc('generatetoaddress', str(n), self.miner_addr)

    def send(self, addr, btc):
        self.btc('-rpcwallet=miner', 'sendtoaddress', addr, str(btc))

    # Electrum (R, E) through rx.py
    def el(self, short, *args, timeout=180):
        p = self.docker('exec', '-w', '/tmp', self.name(short), 'python3', '/stand/rx.py', '--regtest', '-D',
                        f'/work/{short}', *args, timeout=timeout)
        out = p.stdout.strip()
        try:
            return json.loads(out)
        except json.JSONDecodeError:
            return out.strip('"')

    # LND
    def lnd(self, short, *args, timeout=180, check=True):
        p = self.docker('exec', self.name(short), 'lncli', *LND_ARGS, f'--lnddir=/work/{short}',
                        '--rpcserver=127.0.0.1:10009', *args, timeout=timeout, check=check)
        return p

    def lndj(self, short, *args, timeout=180):
        return json.loads(self.lnd(short, *args, timeout=timeout).stdout)

    # CLN
    def cln(self, *args, timeout=180, check=True):
        return self.docker('exec', self.name('scln'), 'lightning-cli', '--network=regtest',
                           '--lightning-dir=/work/scln', *args, timeout=timeout, check=check)

    def clnj(self, *args, timeout=180):
        return json.loads(self.cln(*args, timeout=timeout).stdout)

    # --- bring-up -------------------------------------------------------------------------------------------------
    def up(self, senders):
        for key in ('STAND_IMAGE', 'LND_IMAGE', 'CLN_IMAGE'):
            img = self.images[key]
            got = self.docker('image', 'inspect', '-f', '{{.Id}}', img, check=False).stdout.strip()
            if got != img:
                raise StandError(f'the pinned image {key}={img} is not on this machine')
        self.docker('network', 'create', '--internal', '--label', self.label, self.net)
        subnet = json.loads(self.docker('network', 'inspect', '-f', '{{json .IPAM.Config}}', self.net).stdout)[0]['Subnet']
        self.start('btc', 'STAND_IMAGE', 'bitcoind', '-regtest', '-datadir=/work/btc', '-server=1', '-listen=0',
                   '-txindex=1', '-txospenderindex=1', '-fallbackfee=0.0002', '-rpcuser=u', '-rpcpassword=p', '-rpcbind=0.0.0.0',
                   f'-rpcallowip={subnet}', '-rpcallowip=127.0.0.1', '-zmqpubrawblock=tcp://0.0.0.0:28332',
                   '-zmqpubrawtx=tcp://0.0.0.0:28333', '-printtoconsole=0')
        self.wait('bitcoind', lambda: self.btc('getblockchaininfo') and True)
        self.btc('createwallet', 'miner')
        self.miner_addr = self.btc('-rpcwallet=miner', 'getnewaddress')
        self.mine(101)
        self.start('ex', 'STAND_IMAGE', 'electrumx_server', extra=[
            '-e', 'COIN=Bitcoin', '-e', 'NET=regtest', '-e', 'DB_ENGINE=leveldb',
            '-e', 'DAEMON_URL=http://u:p@btc:18443/', '-e', 'DB_DIRECTORY=/work/ex',
            '-e', 'SERVICES=tcp://0.0.0.0:51001', '-e', 'PEER_DISCOVERY=off', '-e', 'PEER_ANNOUNCE=',
            '-e', 'COST_SOFT_LIMIT=0', '-e', 'COST_HARD_LIMIT=0'])
        self.wait('electrumx', lambda: 'TCP server listening' in self.docker('logs', self.name('ex')).stderr
                  + self.docker('logs', self.name('ex')).stdout)
        self.say(f'bitcoind and electrumx up (network {self.net}, {subnet}, internal)')

        # the Electrum wallets: made offline in their own containers, then the daemons
        el_nodes = ['r'] + (['sel'] if 'electrum' in senders else [])
        for short in el_nodes:
            os.makedirs(os.path.join(self.work, short), exist_ok=True)
            self.docker('run', '--rm', '--network', 'none', '--user', f'{os.getuid()}:{os.getgid()}', '--cap-drop',
                        'ALL', '--security-opt', 'no-new-privileges', '-e', 'HOME=/tmp', '-e',
                        'PYTHONDONTWRITEBYTECODE=1', '--label', self.label, '-v', f'{self.work}:/work',
                        '-v', f'{self.a.tree}:/tree:ro', '-v', f'{HERE}:/stand:ro', '-w', '/tmp',
                        self.images['STAND_IMAGE'], 'python3', '/stand/rx.py', '--regtest', '-D', f'/work/{short}',
                        '--offline', 'create')
            cfg_path = os.path.join(self.work, short, 'regtest', 'config')
            cfg = json.load(open(cfg_path)) if os.path.exists(cfg_path) else {}
            cfg.update({'server': 'ex:51001:t', 'oneserver': True, 'config_version': 3, 'auto_connect': False, 'use_gossip': True,
                        'rpcuser': 'stand', 'rpcpassword': f'stand-{short}', 'rpcport': 7777, 'rpchost': '127.0.0.1',
                        'log_to_file': False})
            if short == 'r':
                cfg['lightning_listen'] = '0.0.0.0:9735'
            json.dump(cfg, open(cfg_path, 'w'))
            self.start(short, 'STAND_IMAGE', 'python3', '/stand/rx.py', '--regtest', '-D', f'/work/{short}',
                       'daemon', '-v', extra=['-v', f'{self.a.tree}:/tree:ro', '-v', f'{HERE}:/stand:ro', '-w', '/tmp'])
        for short in el_nodes:
            self.wait(f'{short} daemon', lambda s=short: self.el(s, 'load_wallet') is not None and
                      bool(self.el(s, 'getinfo')))
        self.node['r'] = self.el('r', 'nodeid').split('@')[0]
        self.say('R (the tree\'s Electrum daemon) up, node', self.node['r'][:16])

        lnds = list(PEERS) + (['slnd'] if 'lnd' in senders else [])
        for short in lnds:
            self.start(short, 'LND_IMAGE', '--bitcoin.regtest', '--bitcoin.node=bitcoind',
                       '--bitcoind.rpchost=btc:18443', '--bitcoind.rpcuser=u', '--bitcoind.rpcpass=p',
                       '--bitcoind.zmqpubrawblock=tcp://btc:28332', '--bitcoind.zmqpubrawtx=tcp://btc:28333',
                       f'--lnddir=/work/{short}', '--noseedbackup', '--listen=0.0.0.0:9735',
                       '--rpclisten=127.0.0.1:10009', '--norest', f'--alias={short}', '--debuglevel=info')
        if 'cln' in senders:
            self.start('scln', 'CLN_IMAGE', '--network=regtest', '--lightning-dir=/work/scln',
                       '--bitcoin-rpcconnect=btc', '--bitcoin-rpcport=18443', '--bitcoin-rpcuser=u',
                       '--bitcoin-rpcpassword=p', '--addr=0.0.0.0:9735', '--log-level=debug',
                       '--log-file=/work/scln/log', '--alias=scln', '--force-feerates=2500',
                       entrypoint='lightningd')
        for short in lnds:
            self.wait(f'{short} synced', lambda s=short: self.lndj(s, 'getinfo')['synced_to_chain'] is True, tries=90)
            self.node[short] = self.lndj(short, 'getinfo')['identity_pubkey']
        if 'cln' in senders:
            self.wait('scln up', lambda: bool(self.clnj('getinfo')['id']), tries=90)
            self.node['scln'] = self.clnj('getinfo')['id']
        self.say('LND', ', '.join(lnds), ('and CLN scln ' if 'cln' in senders else '') + 'up')

        # funds
        for short in lnds:
            self.send(self.lndj(short, 'newaddress', 'p2wkh')['address'], 0.2)
        if 'cln' in senders:
            self.send(self.clnj('newaddr')['bech32'], 0.2)
        if 'electrum' in senders:
            self.send(self.el('sel', 'getunusedaddress'), 0.2)
        self.mine(6)
        for short in lnds:
            self.wait(f'{short} funded', lambda s=short: int(self.lndj(s, 'walletbalance')['confirmed_balance']) > 0
                      and self.lndj(s, 'getinfo')['synced_to_chain'] is True, tries=90)
        if 'cln' in senders:
            self.wait('scln funded', lambda: any(o['status'] == 'confirmed' for o in self.clnj('listfunds')['outputs']),
                      tries=90)
        if 'electrum' in senders:
            self.wait('sel funded', lambda: Decimal(self.el('sel', 'getbalance').get('confirmed', '0')) > 0, tries=90)
        self.say('LND nodes, CLN and the Electrum sender funded 0.2 BTC each')

        # P_i → R: private, the owner's shape
        for p in PEERS:
            cap = self.peer_capacity(TARGET_SAT[p])
            self.lnd(p, 'connect', f'{self.node["r"]}@{self.ip["r"]}:9735')
            self.wait(f'{p} opens to R', lambda p=p, cap=cap: self.lnd(
                p, 'openchannel', f'--node_key={self.node["r"]}', f'--local_amt={cap}', f'--push_amt={PUSH_SAT}',
                '--private').returncode == 0, tries=15, delay=3)
            self.say(f'{p} opened a private channel of {cap} sat to R, {PUSH_SAT} pushed')
        # senders → P_i
        for p in PEERS:
            uri = f'{self.node[p]}@{self.ip[p]}:9735'
            if 'lnd' in senders:
                self.lnd('slnd', 'connect', uri)
                self.wait(f'slnd opens to {p}', lambda p=p: self.lnd(
                    'slnd', 'openchannel', f'--node_key={self.node[p]}', f'--local_amt={S_CHAN_SAT}',
                    check=False).returncode == 0, tries=15, delay=3)
            if 'cln' in senders:
                self.cln('connect', uri)
                self.wait(f'scln opens to {p}', lambda p=p: self.cln('fundchannel', self.node[p], str(S_CHAN_SAT),
                                                                     check=False).returncode == 0, tries=15, delay=3)
            if 'electrum' in senders:
                self.wait(f'sel opens to {p}', lambda uri=uri: bool(self.el(
                    'sel', 'open_channel', uri, str(Decimal(S_CHAN_SAT) / 100_000_000))), tries=15, delay=3)
            self.mine(1)
        self.mine(6)
        self.wait('every channel active', lambda: self.all_active(senders), tries=60, delay=3, mine=True)
        self.mine(6)
        # R's hints carry the peers' real policy (their channel_update reached R), else senders see fee errors first
        self.wait('R knows its peers\' policies', self.hints_real, tries=40, delay=3, mine=True)
        self.baseline = {c['remote_pubkey']: c['local_balance'] for c in self.el('r', 'list_channels')}
        self.say('every channel active; R\'s local balance per peer:',
                 {self.peer_of(k): v for k, v in self.baseline.items()})

    @staticmethod
    def peer_capacity(target_sat):
        # inbound ≈ capacity − push − R's reserve (1 % of the capacity) − the opener's commitment fee and anchors
        return int((target_sat + PUSH_SAT + 4_000) / Decimal('0.99') / 1000 + 1) * 1000

    def peer_of(self, node_id):
        for k, v in self.node.items():
            if v == node_id:
                return k
        return node_id[:12]

    def all_active(self, senders):
        rc = self.el('r', 'list_channels')
        if len(rc) != 3 or any(c['state'] != 'OPEN' or c['peer_state'] != 'GOOD' for c in rc):
            return False
        for p in PEERS:
            if not all(c['active'] for c in self.lndj(p, 'listchannels')['channels']):
                return False
        if 'lnd' in senders:
            ch = self.lndj('slnd', 'listchannels')['channels']
            if len(ch) != 3 or not all(c['active'] for c in ch):
                return False
        if 'cln' in senders:
            ch = self.clnj('listpeerchannels')['channels']
            if len(ch) != 3 or any(c['state'] != 'CHANNELD_NORMAL' for c in ch):
                return False
        if 'electrum' in senders:
            ch = self.el('sel', 'list_channels')
            if len(ch) != 3 or any(c['state'] != 'OPEN' or c['peer_state'] != 'GOOD' for c in ch):
                return False
        return True

    def hints_real(self):
        req = self.el('r', 'add_request', '0', '--lightning', '--expiry', '60', '--memo', 'probe')
        dec = self.el('r', 'stand_decode', req['lightning_invoice'])
        self.el('r', 'delete_request', req['request_id'])
        return len(dec['hints']) == 3 and all(h[0]['cltv_delta'] != 1 for h in dec['hints'])

    # --- measuring ------------------------------------------------------------------------------------------------
    def heights_equal(self, sender):
        tip = int(self.btc('getblockcount'))
        got = [int(self.el('r', 'getinfo')['blockchain_height'])]
        got += [int(self.lndj(p, 'getinfo')['block_height']) for p in PEERS]
        if sender == 'lnd':
            got.append(int(self.lndj('slnd', 'getinfo')['block_height']))
        elif sender == 'cln':
            got.append(int(self.clnj('getinfo')['blockheight']))
        elif sender == 'electrum':
            got.append(int(self.el('sel', 'getinfo')['blockchain_height']))
        return all(h == tip for h in got)

    def settled(self):
        return all(c['local_unsettled_sent'] == 0 and c['remote_unsettled_sent'] == 0
                   for c in self.el('r', 'list_channels'))

    def restore(self):
        """R pays each peer back what its channel took since the baseline (a direct channel: one part, no fee)"""
        for c in self.el('r', 'list_channels'):
            delta = c['local_balance'] - self.baseline[c['remote_pubkey']]
            if delta <= 0:
                continue
            p = self.peer_of(c['remote_pubkey'])
            pr = self.lndj(p, 'addinvoice', f'--amt={delta}')['payment_request']
            res = self.el('r', 'lnpay', pr, '--timeout', '90', timeout=150)
            if not (isinstance(res, dict) and res.get('success')):
                raise StandError(f'restore: R could not pay {p} back {delta} sat: {str(res)[:300]}')
        self.wait('R settled after the restore', self.settled, tries=60, delay=2)

    def inbound(self):
        d = self.el('r', 'stand_recv')
        rows = [dict(peer=self.peer_of(r['node_id']), r_sat=r['gives_msat'] // 1000, counted=r['counted'])
                for r in d['rows'] if r['counted'] and r['gives_msat'] is not None]
        rows.sort(key=lambda r: -r['r_sat'])
        x = d['one_payment_sat']
        big = [r['r_sat'] for r in rows if r['r_sat'] >= MIN_PART_SAT]
        # the stand's own M — a second implementation of the owner's rule, from the rows of the window, whole sat
        m = x if len(rows) < 2 else max(x, int(M_SHARE * sum(big)))
        return dict(rows=rows, x_sat=x, sum_sat=sum(big), m_stand_sat=m, m_product_sat=d['product_parts_sat'])

    def pay(self, sender, bolt11, amount_sat, amountless):
        """the sender's own outcome: (ok, parts, its error text)"""
        if sender == 'lnd':
            self.lnd('slnd', 'resetmc', check=False)
            args = ['payinvoice', '--force', '--json', '--timeout=90s']
            if amountless:
                args.append(f'--amt={amount_sat}')
            p = self.lnd('slnd', *args, bolt11, timeout=200, check=False)
            text = p.stdout.strip()
            final = None
            dec = json.JSONDecoder()
            i = 0
            while i < len(text):   # payinvoice --json prints a stream of objects; the last one is the outcome
                while i < len(text) and text[i].isspace():
                    i += 1
                if i >= len(text):
                    break
                try:
                    obj, i = dec.raw_decode(text, i)
                    final = obj
                except json.JSONDecodeError:
                    break
            if final is None:
                return False, None, (p.stderr or text).strip()[-400:]
            ok = final.get('status') == 'SUCCEEDED'
            parts = sum(1 for h in final.get('htlcs', []) if h.get('status') == 'SUCCEEDED')
            return ok, parts, None if ok else f"{final.get('status')} {final.get('failure_reason')}"
        if sender == 'cln':
            args = ['-k', 'xpay', f'invstring={bolt11}', 'retry_for=90']
            if amountless:
                args.append(f'amount_msat={amount_sat * 1000}')
            p = self.cln(*args, timeout=200, check=False)
            # lightning-cli prints xpay's progress notices as text lines before the JSON answer
            lines = p.stdout.splitlines()
            start = next((i for i, ln in enumerate(lines) if ln.startswith('{')), None)
            try:
                res = json.loads('\n'.join(lines[start:])) if start is not None else None
            except json.JSONDecodeError:
                res = None
            if not isinstance(res, dict):
                return False, None, (p.stderr or p.stdout).strip()[-400:]
            if p.returncode == 0 and 'payment_preimage' in res:
                return True, res.get('successful_parts'), None
            return False, None, (res.get('message') or json.dumps(res))[:400]
        if sender == 'electrum':
            if amountless:
                return None, None, 'n/a: lnpay of the command line takes no amount for an invoice without one'
            self.el('sel', 'reset_liquidity_hints')
            res = self.el('sel', 'lnpay', bolt11, '--timeout', '330', timeout=360)
            if isinstance(res, dict):
                ok = bool(res.get('success'))
                errs = [str(x[-1]) for x in res.get('log', []) if x and x[-1]]
                return ok, None, None if ok else ('; '.join(errs[-3:]) or 'failed')[:400]
            return False, None, str(res)[:400]
        raise StandError(f'unknown sender {sender}')

    def case(self, sender, case):
        self.restore()
        inb = self.inbound()
        amountless = case.startswith('any:')
        lnurlw = case.startswith('lnurlw:')
        spec = case.split(':')[-1]
        amount = (inb['m_stand_sat'] if spec == 'M'
                  else (inb['x_sat'] + inb['m_stand_sat']) // 2 if spec == 'mid' else int(spec))
        before = {c['remote_pubkey']: c['local_balance'] for c in self.el('r', 'list_channels')}
        # every node at bitcoind's height first: a sender whose chain view lags sets a CLTV the receiver finds «unreasonably
        # close» (measured 08.12: CLN right after the bring-up's blocks, R failing every part of the first case).
        # BR-541: before the invoice is made, so it is paid right after (the LNURL-withdraw invoice lives 120 s)
        self.wait('every node at the chain tip', lambda: self.heights_equal(sender), tries=60, delay=2)
        if lnurlw:
            req = self.el('r', 'stand_lnurlw', str(amount))
        else:
            req = self.el('r', 'add_request', '0' if amountless else str(Decimal(amount) / 100_000_000), '--lightning',
                          '--expiry', '900', '--memo', f'{sender} {case}')
        bolt11 = req['lightning_invoice']
        dec = self.el('r', 'stand_decode', bolt11)
        t0 = time.time()
        ok, parts, err = self.pay(sender, bolt11, amount, amountless)
        secs = round(time.time() - t0)
        self.wait('R settled after the payment', self.settled, tries=90, delay=2)
        status = self.el('r', 'get_request', req['request_id'])
        after = {c['remote_pubkey']: c['local_balance'] for c in self.el('r', 'list_channels')}
        took = {self.peer_of(k): after[k] - before[k] for k in after}
        arrived = status.get('status_str') == 'Paid' or status.get('status') == 3
        hint_peers = sorted(self.peer_of(h[0]['node_id']) for h in dec['hints'])
        row = dict(sender=sender, case=case, amount_sat=amount, amountless=amountless, inbound=inb,
                   path='lnurlw' if lnurlw else 'request',
                   invoice=dict(basic_mpp=dec['basic_mpp'], hints=hint_peers, amount_msat=dec['amount_msat']),
                   sender_ok=ok, parts=parts, error=err, arrived=arrived, took_sat=took, seconds=secs,
                   request_status=status.get('status_str'))
        self.say(f'{sender} {case} ({amount} sat): {"ARRIVED" if arrived else "failed"}'
                 f'{"" if ok is None else f", sender ok={ok}"}{f", parts {parts}" if parts else ""}, took {took}'
                 f'{f" — {err}" if err else ""}')
        return row

    def collect_logs(self):
        for short in ('btc', 'ex', 'r', 'p1', 'p2', 'p3', 'slnd', 'scln', 'sel'):
            p = self.docker('logs', self.name(short), check=False, timeout=60)
            if p.returncode == 0:
                with open(os.path.join(self.out, f'log-{short}.txt'), 'w') as f:
                    f.write(p.stdout)
                    f.write(p.stderr)

    def down(self):
        ids = self.docker('ps', '-aq', '--filter', f'label={self.label}', check=False).stdout.split()
        if ids:
            self.docker('rm', '-f', *ids, check=False, timeout=120)
        self.docker('network', 'rm', self.net, check=False)


def table(rows, label):
    cases = []
    for r in rows:
        if r['case'] not in cases:
            cases.append(r['case'])
    senders = []
    for r in rows:
        if r['sender'] not in senders:
            senders.append(r['sender'])
    by = {(r['sender'], r['case']): r for r in rows}
    head = ['sender'] + [f"{c} ({by[(senders[0], c)]['amount_sat']} sat)" if c == 'M' and (senders[0], c) in by
                         else c for c in cases]
    out = [f'Receiver: {label}', '', '| ' + ' | '.join(head) + ' |', '|' + '---|' * len(head)]
    for s in senders:
        cells = [s]
        for c in cases:
            r = by.get((s, c))
            if r is None:
                cells.append('—')
            elif r['sender_ok'] is None:
                cells.append(r['error'].split(':')[0])
            elif r['arrived']:
                took = ' / '.join(f"{k} {v}" for k, v in sorted(r['took_sat'].items()) if v)
                parts = f" ({r['parts']} parts)" if r['parts'] else ''
                cells.append(f"arrived{parts}: {took}")
            else:
                cells.append(f"failed: {(r['error'] or '').replace('|', '/')}")
        out.append('| ' + ' | '.join(cells) + ' |')
    out.append('')
    out.append('Inbound read before each case (sat, by the rows of «Can receive»), invoice route hints and basic_mpp:')
    out.append('')
    out.append('| sender | case | r (p1/p2/p3) | X | Σ (r ≥ 10 000) | M stand | M product | hints | basic_mpp |')
    out.append('|---|---|---|---|---|---|---|---|---|')
    for r in rows:
        inb = r['inbound']
        rr = {x['peer']: x['r_sat'] for x in inb['rows']}
        out.append(f"| {r['sender']} | {r['case']} | {rr.get('p1')}/{rr.get('p2')}/{rr.get('p3')} | {inb['x_sat']} | "
                   f"{inb['sum_sat']} | {inb['m_stand_sat']} | {inb['m_product_sat']} | {','.join(r['invoice']['hints'])}"
                   f" | {r['invoice']['basic_mpp']} |")
    return '\n'.join(out) + '\n'


def lnurlw_hint_misses(rows):
    """BR-541: the `lnurlw:` rows whose invoice does not name every peer M counts (the inbound rows taking at least
    MIN_PART_SAT, read just before): (sender, case, hints, expected)"""
    out = []
    for r in rows:
        if r.get('path') != 'lnurlw' or not r['inbound'].get('rows'):
            continue
        want = sorted(x['peer'] for x in r['inbound']['rows'] if x['r_sat'] >= MIN_PART_SAT)
        if r['invoice']['hints'] != want:
            out.append((r['sender'], r['case'], r['invoice']['hints'], want))
    return out


def m_mismatches(rows):
    """the rows where the tree's own M (stand_recv's product figure) differs from the stand's M of the same read — the
    stand's verdict on the rule (a tree without the figure, None, is not compared)"""
    return [(r['sender'], r['case'], r['inbound']['m_product_sat'], r['inbound']['m_stand_sat']) for r in rows
            if r['inbound'].get('m_product_sat') is not None
            and r['inbound']['m_product_sat'] != r['inbound']['m_stand_sat']]


def main():
    if len(sys.argv) == 3 and sys.argv[1] == '--check-results':   # the verdict of a recorded run, offline
        bad = m_mismatches(json.load(open(sys.argv[2]))['rows'])
        print('M MISMATCH (sender, case, product, stand):' if bad else 'M: product == stand on every row', bad or '')
        sys.exit(1 if bad else 0)
    ap = argparse.ArgumentParser()
    ap.add_argument('--run', required=True)
    ap.add_argument('--work', required=True)
    ap.add_argument('--tree', required=True)
    ap.add_argument('--label', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--senders', default='lnd,cln,electrum')
    ap.add_argument('--cases', default='600000,900000,1200000,M,1340000,any:900000,any:1200000')
    a = ap.parse_args()
    signal.signal(signal.SIGTERM, _term)
    signal.signal(signal.SIGHUP, _term)
    senders = [s for s in a.senders.split(',') if s]
    for s in senders:
        if s not in ('lnd', 'cln', 'electrum'):
            sys.exit(f'mpp: unknown sender {s}')
    cases = [c for c in a.cases.split(',') if c]
    os.makedirs(a.out, exist_ok=True)
    st = Stand(a)
    rows = []
    rc = 0
    try:
        st.up(senders)
        for s in senders:
            for c in cases:
                try:
                    rows.append(st.case(s, c))
                except StandError as e:
                    st.say(f'{s} {c}: STAND ERROR {e}')
                    rows.append(dict(sender=s, case=c, amount_sat=None, error=f'stand error: {e}', sender_ok=False,
                                     arrived=False, parts=None, took_sat={}, invoice=dict(hints=[], basic_mpp=None),
                                     inbound=dict(rows=[], x_sat=None, sum_sat=None, m_stand_sat=None,
                                                  m_product_sat=None)))
                    rc = 1
                with open(os.path.join(a.out, 'results.json'), 'w') as f:
                    json.dump(dict(label=a.label, rows=rows), f, indent=1)
        with open(os.path.join(a.out, 'table.md'), 'w') as f:
            f.write(table(rows, a.label))
        print(table(rows, a.label))
        bad = m_mismatches(rows)
        if bad:   # the tree's M is not the owner's rule: the run is red
            st.say('M MISMATCH (sender, case, product, stand):', bad)
            rc = rc or 3
        miss = lnurlw_hint_misses(rows)
        if miss:  # BR-541: an LNURL-withdraw invoice without the hints of M's channels
            st.say('LNURLW HINTS MISS (sender, case, hints, expected):', miss)
            rc = rc or 4
    except (StandError, subprocess.TimeoutExpired) as e:
        st.say(f'FAILED: {e}')
        rc = 2
    finally:
        try:
            st.collect_logs()
        finally:
            with open(os.path.join(a.out, 'stand.log'), 'w') as f:
                f.write('\n'.join(st.log_lines) + '\n')
            st.down()
    sys.exit(rc)


if __name__ == '__main__':
    main()
