"""Platurum (BR-610): the regtest BOLT12 stand — offers made by a real CLN node, with CLN's own `decode` of each, recorded
as the expected values of the offer reader's cell (tests/test_bolt12.py, TestBolt12ClnOffers). Our code does not run here:
the stand only records what CLN makes and how CLN reads it.

Topology (one internal Docker network, nothing published, every container by the image ID pinned in the images.env files
of ../emulator (STAND_IMAGE: bitcoind) and ../regtest-mpp (CLN_IMAGE), read from there, never repeated):

    a   CLN: offers with an amount, without an amount ('any'), with issuer + quantity_max + absolute_expiry
    b   CLN: the fronting node of c
    c   CLN with --payment-fronting-node=<b>: its offer carries blinded paths through b (c funds a channel to b first)

usage: python3 -I -B stand.py --run <id> --work <dir> --out <evidence dir>
Writes <out>/offers.json (the fixture), <out>/stand.log and every node's log; exit 0 when every offer was recorded,
1 when an offer could not be made or decoded, 2 when the bring-up failed."""
import argparse
import datetime
import json
import os
import signal
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
CLN_NODES = ('a', 'b', 'c')
CHANNEL_SAT = 1_000_000


class StandError(Exception):
    pass


def _term(signum, frame):
    raise SystemExit(128 + signum)


def read_env(path):
    out = {}
    with open(path) as f:
        for line in f:
            if '=' in line and not line.startswith('#'):
                k, v = line.strip().split('=', 1)
                out[k] = v
    return out


class Stand:
    def __init__(self, a):
        self.run = a.run
        self.work = a.work
        self.out = a.out
        self.net = f'prb12-{a.run}'
        self.label = f'platurum.bolt12.run={a.run}'
        self.images = {'STAND_IMAGE': read_env(os.path.join(HERE, '..', 'emulator', 'images.env'))['STAND_IMAGE'],
                       'CLN_IMAGE': read_env(os.path.join(HERE, '..', 'regtest-mpp', 'images.env'))['CLN_IMAGE']}
        self.node = {}
        self.ip = {}
        self.log_lines = []

    # --- plumbing ---------------------------------------------------------------------------------------------------
    def say(self, *msg):
        line = f'[{time.strftime("%H:%M:%S")}] bolt12: ' + ' '.join(str(m) for m in msg)
        print(line, flush=True)
        self.log_lines.append(line)

    def docker(self, *args, timeout=180, check=True):
        p = subprocess.run(['docker', *args], capture_output=True, text=True, timeout=timeout)
        if check and p.returncode != 0:
            raise StandError(f'docker {" ".join(args[:4])}…: exit {p.returncode}: {(p.stderr or p.stdout).strip()[-800:]}')
        return p

    def name(self, short):
        return f'prb12-{self.run}-{short}'

    def start(self, short, image_key, *cmd, entrypoint=None):
        os.makedirs(os.path.join(self.work, short), exist_ok=True)
        args = ['run', '-d', '--pull', 'never', '--network', self.net, '--network-alias', short, '--name', self.name(short),
                '--user', f'{os.getuid()}:{os.getgid()}', '--cap-drop', 'ALL', '--security-opt', 'no-new-privileges',
                '--memory', '1g', '--pids-limit', '512', '-e', 'HOME=/tmp', '--label', self.label,
                '-v', f'{self.work}:/work']
        if entrypoint:
            args += ['--entrypoint', entrypoint]
        self.docker(*args, self.images[image_key], *cmd)
        insp = self.docker('inspect', '-f', '{{json .NetworkSettings.Networks}}', self.name(short))
        self.ip[short] = json.loads(insp.stdout)[self.net]['IPAddress']

    def wait(self, what, fn, tries=90, delay=2):
        last = None
        for _ in range(tries):
            try:
                if fn():
                    return
            except (StandError, ValueError, KeyError, json.JSONDecodeError, subprocess.TimeoutExpired) as e:
                last = e
            time.sleep(delay)
        raise StandError(f'{what}: not reached{f" (last error: {last})" if last else ""}')

    def btc(self, *args):
        return self.docker('exec', self.name('btc'), 'bitcoin-cli', '-regtest', '-datadir=/work/btc', '-rpcuser=u',
                           '-rpcpassword=p', *args, timeout=60).stdout.strip()

    def mine(self, n):
        self.btc('generatetoaddress', str(n), self.miner_addr)

    def cln(self, short, *args, check=True):
        """lightning-cli with named parameters (-k): every value is one argv element, nothing passes a shell"""
        p = self.docker('exec', self.name(short), 'lightning-cli', '--network=regtest', f'--lightning-dir=/work/{short}',
                        '-k', *args, check=check)
        return json.loads(p.stdout) if p.returncode == 0 else p

    def start_cln(self, short, *extra):
        self.start(short, 'CLN_IMAGE', '--network=regtest', f'--lightning-dir=/work/{short}', '--bitcoin-rpcconnect=btc',
                   '--bitcoin-rpcport=18443', '--bitcoin-rpcuser=u', '--bitcoin-rpcpassword=p', '--addr=0.0.0.0:9735',
                   '--log-level=debug', f'--log-file=/work/{short}/log', f'--alias={short}', '--force-feerates=2500',
                   *extra, entrypoint='lightningd')
        self.wait(f'{short} up', lambda: bool(self.cln(short, 'getinfo')['id']))
        self.node[short] = self.cln(short, 'getinfo')['id']

    # --- bring-up -------------------------------------------------------------------------------------------------
    def up(self):
        for key, img in self.images.items():
            got = self.docker('image', 'inspect', '-f', '{{.Id}}', img, check=False).stdout.strip()
            if got != img:
                raise StandError(f'the pinned image {key}={img} is not on this machine')
        self.docker('network', 'create', '--internal', '--label', self.label, self.net)
        subnet = json.loads(self.docker('network', 'inspect', '-f', '{{json .IPAM.Config}}', self.net).stdout)[0]['Subnet']
        self.start('btc', 'STAND_IMAGE', 'bitcoind', '-regtest', '-datadir=/work/btc', '-server=1', '-listen=0',
                   '-fallbackfee=0.0002', '-rpcuser=u', '-rpcpassword=p', '-rpcbind=0.0.0.0', f'-rpcallowip={subnet}',
                   '-rpcallowip=127.0.0.1', '-printtoconsole=0')
        self.wait('bitcoind', lambda: self.btc('getblockchaininfo') and True)
        self.btc('createwallet', 'miner')
        self.miner_addr = self.btc('-rpcwallet=miner', 'getnewaddress')
        self.mine(101)
        self.say(f'bitcoind up (network {self.net}, {subnet}, internal)')
        self.start_cln('a')
        self.start_cln('b')
        self.start_cln('c', f'--payment-fronting-node={self.node["b"]}')
        self.say('CLN a, b, c up:', ', '.join(f'{k} {v[:16]}' for k, v in self.node.items()))
        self.btc('-rpcwallet=miner', 'sendtoaddress', self.cln('c', 'newaddr')['bech32'], '0.1')
        self.mine(6)
        self.wait('c funded', lambda: any(o['status'] == 'confirmed' for o in self.cln('c', 'listfunds')['outputs']))
        self.cln('c', 'connect', f'id={self.node["b"]}', f'host={self.ip["b"]}', 'port=9735')
        self.cln('c', 'fundchannel', f'id={self.node["b"]}', f'amount={CHANNEL_SAT}')
        self.mine(6)
        self.wait('c-b channel normal', lambda: any(
            ch.get('state') == 'CHANNELD_NORMAL' for ch in self.cln('c', 'listpeerchannels')['channels']))
        self.mine(6)   # announcement depth
        self.say(f'c opened a {CHANNEL_SAT} sat channel to b')

    # --- the offers ---------------------------------------------------------------------------------------------------
    def offers(self):
        expiry = int(time.time()) + 30 * 24 * 3600
        plan = [
            ('amount', 'a', ['amount=50000msat', 'description=Platurum stand: an offer with an amount']),
            ('any amount', 'a', ['amount=any', 'description=Platurum stand: an offer without an amount']),
            ('issuer, quantity_max, absolute_expiry', 'a',
             ['amount=21000msat', 'description=Platurum stand: coffee', 'issuer=Stand Coffee Shop', 'quantity_max=5',
              f'absolute_expiry={expiry}']),
            ('blinded paths (fronting node b)', 'c', ['amount=30000msat', 'description=Platurum stand: fronted by b']),
        ]
        records, failed = [], 0
        for name, short, params in plan:
            made = self.cln(short, 'offer', *params, check=False)
            if not isinstance(made, dict):
                self.say(f'{name}: CLN refused the offer: {(made.stderr or made.stdout).strip()[-400:]}')
                failed += 1
                continue
            decoded = self.cln('a', 'decode', f"string={made['bolt12']}")
            records.append(dict(name=name, made_by=short, offer_params=params, bolt12=made['bolt12'], cln_decode=decoded))
            self.say(f'{name}: {made["bolt12"][:40]}… decoded by CLN with keys {sorted(decoded)}')
        return records, failed

    def collect_logs(self):
        for short in ('btc',) + CLN_NODES:
            p = self.docker('logs', self.name(short), check=False, timeout=60)
            if p.returncode == 0:
                with open(os.path.join(self.out, f'log-{short}.txt'), 'w') as f:
                    f.write(p.stdout)
                    f.write(p.stderr)
            log = os.path.join(self.work, short, 'log')
            if os.path.exists(log):
                with open(log, errors='replace') as src, open(os.path.join(self.out, f'cln-{short}.log'), 'w') as f:
                    f.write(src.read())

    def down(self):
        ids = self.docker('ps', '-aq', '--filter', f'label={self.label}', check=False).stdout.split()
        if ids:
            self.docker('rm', '-f', *ids, check=False, timeout=120)
        self.docker('network', 'rm', self.net, check=False)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--run', required=True)
    ap.add_argument('--work', required=True)
    ap.add_argument('--out', required=True)
    a = ap.parse_args()
    signal.signal(signal.SIGTERM, _term)
    signal.signal(signal.SIGHUP, _term)
    os.makedirs(a.out, exist_ok=True)
    st = Stand(a)
    rc = 0
    try:
        st.up()
        records, failed = st.offers()
        info = st.cln('a', 'getinfo')
        fixture = dict(
            source=dict(stand='contrib/platurum/regtest-bolt12', cln_version=info['version'],
                        cln_image=st.images['CLN_IMAGE'], network='regtest',
                        recorded=datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
                        fronting_node_of_c=st.node['b']),
            offers=records)
        with open(os.path.join(a.out, 'offers.json'), 'w') as f:
            json.dump(fixture, f, indent=1, ensure_ascii=False)
            f.write('\n')
        st.say(f'{len(records)} offers recorded, {failed} not made')
        rc = 1 if failed else 0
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
