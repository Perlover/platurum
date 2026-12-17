"""Platurum (BR-614): the regtest BOLT12 stand, request mode — the tree's wallet W (a daemon of the tree, through wx.py)
asks CLN nodes for invoices over onion messages, announcing onion messages in its init (feature 39, not 38; BR-630)
without forwarding them, and the stand records who relayed what. The expected values are CLN's: its `decode` of every
invoice W received.

Topology (one internal Docker network, nothing published, images by the IDs pinned in ../emulator/images.env
(STAND_IMAGE: bitcoind, electrumx, Electrum's dependencies) and ../regtest-mpp/images.env (CLN_IMAGE, LND_IMAGE)):

    W ──channel──► r (CLN) ──channel──► a (CLN, the recipient: offers with and without an amount)
                  c (CLN, --payment-fronting-node=r) ◄──channels──► r    (its offer: blinded paths through r)
                  x (CLN) ◄──channels──► a                               (no channel with W; M6's recipient)
                  l (LND) ──channel──► a                                 (no channel with W; M5 opens W→l)
    W ──channel──► p (CLN)                                               (started for M8: W→p is p's only channel)

Measurements, in this order (M0 first: when it fails, nothing else is measured — exit 3):
    M0  a's offer with an amount, W choosing its relay itself (its only peer: r): does r deliver the answer to W, which
        does not forward onion messages? Evidence: r's log about W, W's log of the arriving onion message.
    M1  a's offers with and without an amount (the amount given): the invoice against CLN's decode (amount, node id,
        paths); the received invoice is recorded for the cell (tests/bolt12_cln_invoice_test.json).
    M2  c's offer (blinded paths through r), W choosing its relay itself.
    M3  x as the relay, a new connection without a channel (forced in wx.py); M4 the same with l (LND).
    M5  l as the relay over a channel W opens to it (step 1 only through l, step 3 empty: no new connection by the
        harness's construction; the evidence is every sent[].via == [l], ok and equal_to_cln).
    M6  no relay left: step 4, a direct connection to the node x's offer is addressed to — without consent (expected:
        consent needed), then with it.
    M7  W's features as r and l saw them in its init: 39 set, 38 not (BR-630); W's own features the same. x's view is
        not observable after M3 (W's connection to x is closed by then).
    M8  (BR-630) does a peer name W, which announces 39 but does not forward, as the introduction node of its blinded
        paths? The offer's paths (CLN decode) and the invoice_paths of an invoice from the same node, which W requests
        through that node: r (a sample: it has other peers), then p (the decisive topology: a CLN node whose only
        channel is W→p, private as W opens it). W among them: the owner's question before merge.

usage: python3 -I -B request.py --run <id> --work <dir> --out <evidence dir> --tree <the tree>
Writes <out>/request.json, <out>/stand.log and every node's log. Exit 0: every measurement ran (their results are in
request.json, whatever they are); 3: M0 failed (the owner's question); 2: the bring-up failed."""
import argparse
import datetime
import json
import os
import signal
import subprocess
import sys
import time
from decimal import Decimal

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from stand import Stand, StandError, read_env, _term  # noqa: E402

CHANNEL_SAT = 1_000_000
LND_ARGS = ['--network', 'regtest']


class RequestStand(Stand):
    def __init__(self, a):
        Stand.__init__(self, a)
        self.tree = a.tree
        self.images['LND_IMAGE'] = read_env(os.path.join(HERE, '..', 'regtest-mpp', 'images.env'))['LND_IMAGE']
        self.results = {}
        self.fixture = []

    def start(self, short, image_key, *cmd, entrypoint=None, extra=(), memory='1g'):
        os.makedirs(os.path.join(self.work, short), exist_ok=True)
        args = ['run', '-d', '--pull', 'never', '--network', self.net, '--network-alias', short, '--name', self.name(short),
                '--user', f'{os.getuid()}:{os.getgid()}', '--cap-drop', 'ALL', '--security-opt', 'no-new-privileges',
                '--memory', memory, '--pids-limit', '1024', '-e', 'HOME=/tmp', '-e', 'PYTHONDONTWRITEBYTECODE=1',
                '--label', self.label, '-v', f'{self.work}:/work', *extra]
        if entrypoint:
            args += ['--entrypoint', entrypoint]
        self.docker(*args, self.images[image_key], *cmd)
        insp = self.docker('inspect', '-f', '{{json .NetworkSettings.Networks}}', self.name(short))
        self.ip[short] = json.loads(insp.stdout)[self.net]['IPAddress']

    # --- W, the tree's wallet ------------------------------------------------------------------------------------------
    def w(self, *args, timeout=240):
        p = self.docker('exec', '-w', '/tmp', self.name('w'), 'python3', '/stand/wx.py', '--regtest', '-D', '/work/w',
                        *args, timeout=timeout)
        out = p.stdout.strip()
        try:
            return json.loads(out)
        except json.JSONDecodeError:
            return out.strip('"')

    def w_request(self, **spec):
        return self.w('stand_bolt12_request', json.dumps(spec), timeout=300)

    # --- LND ---------------------------------------------------------------------------------------------------------
    def lnd(self, *args, timeout=180, check=True):
        return self.docker('exec', self.name('l'), 'lncli', *LND_ARGS, '--lnddir=/work/l', '--rpcserver=127.0.0.1:10009',
                           *args, timeout=timeout, check=check)

    def lndj(self, *args, timeout=180):
        return json.loads(self.lnd(*args, timeout=timeout).stdout)

    # --- bring-up ------------------------------------------------------------------------------------------------------
    def up(self):
        for key, img in self.images.items():
            got = self.docker('image', 'inspect', '-f', '{{.Id}}', img, check=False).stdout.strip()
            if got != img:
                raise StandError(f'the pinned image {key}={img} is not on this machine')
        self.docker('network', 'create', '--internal', '--label', self.label, self.net)
        subnet = json.loads(self.docker('network', 'inspect', '-f', '{{json .IPAM.Config}}', self.net).stdout)[0]['Subnet']
        self.start('btc', 'STAND_IMAGE', 'bitcoind', '-regtest', '-datadir=/work/btc', '-server=1', '-listen=0',
                   '-txindex=1', '-txospenderindex=1', '-fallbackfee=0.0002', '-rpcuser=u', '-rpcpassword=p',
                   '-rpcbind=0.0.0.0',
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

        # W: made offline in its own container, then the daemon
        mounts = ['-v', f'{self.tree}:/tree:ro', '-v', f'{HERE}:/stand:ro', '-w', '/tmp']
        os.makedirs(os.path.join(self.work, 'w'), exist_ok=True)
        self.docker('run', '--rm', '--pull', 'never', '--network', 'none', '--user', f'{os.getuid()}:{os.getgid()}',
                    '--cap-drop', 'ALL', '--security-opt', 'no-new-privileges', '-e', 'HOME=/tmp',
                    '-e', 'PYTHONDONTWRITEBYTECODE=1', '--label', self.label, '-v', f'{self.work}:/work', *mounts,
                    self.images['STAND_IMAGE'], 'python3', '/stand/wx.py', '--regtest', '-D', '/work/w', '--offline',
                    'create')
        cfg_path = os.path.join(self.work, 'w', 'regtest', 'config')
        cfg = json.load(open(cfg_path)) if os.path.exists(cfg_path) else {}
        cfg.update({'server': 'ex:51001:t', 'oneserver': True, 'config_version': 3, 'auto_connect': False,
                    'use_gossip': True, 'rpcuser': 'stand', 'rpcpassword': 'stand-w', 'rpcport': 7777,
                    'rpchost': '127.0.0.1', 'log_to_file': False})
        json.dump(cfg, open(cfg_path, 'w'))
        self.start('w', 'STAND_IMAGE', 'python3', '/stand/wx.py', '--regtest', '-D', '/work/w', 'daemon', '-v',
                   extra=mounts, memory='2g')
        self.wait('W daemon', lambda: self.w('load_wallet') is not None and bool(self.w('getinfo')))
        self.node['w'] = self.w('nodeid').split('@')[0]

        for short in ('a', 'r', 'x'):
            self.start_cln(short)
        self.start_cln('c', f'--payment-fronting-node={self.node["r"]}')
        self.start('l', 'LND_IMAGE', '--bitcoin.regtest', '--bitcoin.node=bitcoind', '--bitcoind.rpchost=btc:18443',
                   '--bitcoind.rpcuser=u', '--bitcoind.rpcpass=p', '--bitcoind.zmqpubrawblock=tcp://btc:28332',
                   '--bitcoind.zmqpubrawtx=tcp://btc:28333', '--lnddir=/work/l', '--noseedbackup',
                   '--listen=0.0.0.0:9735', '--rpclisten=127.0.0.1:10009', '--norest', '--alias=l', '--debuglevel=info')
        self.wait('l synced', lambda: self.lndj('getinfo')['synced_to_chain'] is True, tries=90)
        self.node['l'] = self.lndj('getinfo')['identity_pubkey']
        self.say('up:', ', '.join(f'{k} {v[:16]}' for k, v in self.node.items()))

        # funds
        for short in ('a', 'r', 'r', 'x', 'c'):  # r opens two channels: two outputs (no spending of unconfirmed change)
            self.btc('-rpcwallet=miner', 'sendtoaddress', self.cln(short, 'newaddr')['bech32'], '0.2')
        self.btc('-rpcwallet=miner', 'sendtoaddress', self.lndj('newaddress', 'p2wkh')['address'], '0.2')
        self.btc('-rpcwallet=miner', 'sendtoaddress', self.w('getunusedaddress'), '0.2')
        self.mine(6)
        for short in ('a', 'r', 'x', 'c'):
            self.wait(f'{short} funded', lambda s=short: any(
                o['status'] == 'confirmed' for o in self.cln(s, 'listfunds')['outputs']))
        self.wait('l funded', lambda: int(self.lndj('walletbalance')['confirmed_balance']) > 0)
        self.wait('W funded', lambda: Decimal(self.w('getbalance').get('confirmed', '0')) > 0)

        # channels: r→a, x→a, c→r, r→c (c's inbound, for its invoices), a→x (x's inbound) (CLN), l→a (LND), W→r (W)
        for opener, peer in (('r', 'a'), ('x', 'a'), ('c', 'r'), ('r', 'c'), ('a', 'x')):
            self.cln(opener, 'connect', f'id={self.node[peer]}', f'host={self.ip[peer]}', 'port=9735')
            self.cln(opener, 'fundchannel', f'id={self.node[peer]}', f'amount={CHANNEL_SAT}')
        self.lnd('connect', f'{self.node["a"]}@{self.ip["a"]}:9735')
        self.wait('l opens to a', lambda: self.lnd('openchannel', f'--node_key={self.node["a"]}',
                                                   f'--local_amt={CHANNEL_SAT}', check=False).returncode == 0,
                  tries=15, delay=3)
        self.wait('W opens to r', lambda: bool(self.w(
            'open_channel', f'{self.node["r"]}@{self.ip["r"]}:9735', str(Decimal(CHANNEL_SAT) / 100_000_000))),
            tries=15, delay=3)
        self.mine(6)
        self.wait('W-r channel open', lambda: any(c['state'] == 'OPEN' for c in self.w('list_channels')), tries=60)
        self.mine(6)  # announcement depth
        want = {self.node[k] for k in ('a', 'r', 'x', 'c', 'l')}
        self.wait('W knows the map', lambda: want <= set(self.w('stand_om_map')['nodes']), tries=120, delay=3)
        self.say('channels open; W knows', len(self.w('stand_om_map')['nodes']), 'nodes')

    # --- measurements -------------------------------------------------------------------------------------------------
    def offer(self, short, *params):
        return self.cln(short, 'offer', *params)['bolt12']

    def check_invoice(self, res):
        """CLN's decode of the invoice W received (the expected values) against what W returned"""
        if not res.get('ok'):
            return None
        dec = self.cln('a', 'decode', f"string={res['invoice']}")
        expected = dict(amount_msat=dec.get('invoice_amount_msat'), node_id=dec.get('invoice_node_id'),
                        paths=[p.get('first_node_id') for p in dec.get('invoice_paths', [])])
        got = dict(amount_msat=res['invoice_amount_msat'], node_id=res['invoice_node_id'], paths=res['invoice_paths'])
        return dict(cln_decode=dec, expected=expected, got=got, equal=expected == got)

    def measure(self, key, **spec):
        res = self.w_request(**spec)
        res['check'] = self.check_invoice(res)
        self.results[key] = res
        relays = sorted({s['via'][0][:16] for s in res.get('sent', []) if s['via']})
        self.say(f'{key}: ok={res.get("ok")} kind={res.get("kind")} relays={relays} '
                 f'equal_to_cln={res["check"]["equal"] if res.get("check") else None} in {res.get("seconds")} s')
        return res

    def m0(self):
        offer = self.offer('a', 'amount=50000msat', 'description=Platurum stand: M0')
        res = self.measure('M0', offer=offer, amount_msat=50000)
        wlog = self.docker('logs', self.name('w'), check=False).stderr
        rlog_path = os.path.join(self.work, 'r', 'log')
        rlog = open(rlog_path, errors='replace').read() if os.path.exists(rlog_path) else ''
        res['evidence'] = dict(
            w_onion_message_lines=[ln for ln in wlog.splitlines() if 'onion' in ln.lower()][-20:],
            r_lines_about_w=[ln for ln in rlog.splitlines() if self.node['w'][:16] in ln
                             and 'onion' in ln.lower()][-20:])
        return bool(res.get('ok'))

    def features_seen(self):
        seen = {}
        for short in ('r', 'x'):
            peers = self.cln(short, 'listpeers', f'id={self.node["w"]}')['peers']
            seen[short] = peers[0].get('features') if peers else None
        peers = [p for p in self.lndj('listpeers')['peers'] if p['pub_key'] == self.node['w']]
        seen['l'] = sorted(int(b) for b in peers[0]['features']) if peers else None
        return seen

    def rest(self):
        self.results['M7_before'] = dict(w=self.w('stand_om_state'), seen=self.features_seen())
        any_offer = self.offer('a', 'amount=any', 'description=Platurum stand: any amount')
        self.measure('M1_amount', offer=self.offer('a', 'amount=21000msat', 'description=Platurum stand: M1'),
                     amount_msat=21000)
        self.measure('M1_any', offer=any_offer, amount_msat=21000)
        self.fixture = [dict(name=key, invoice=self.results[key]['invoice'], received_at=self.results[key]['received_at'],
                             cln_decode=self.results[key]['check']['cln_decode'])
                        for key in ('M1_amount', 'M1_any') if self.results[key].get('ok')]
        self.measure('M2_paths', offer=self.offer('c', 'amount=30000msat', 'description=Platurum stand: M2'),
                     amount_msat=30000)
        m_offer = self.offer('a', 'amount=10000msat', 'description=Platurum stand: relays')
        self.measure('M3_x_no_channel', offer=m_offer, amount_msat=10000, relay=self.node['x'],
                     relay_address=f'{self.ip["x"]}:9735')
        self.results['M7_x'] = self.features_seen()  # x saw W while it was connected? (closed after: None expected)
        self.measure('M4_l_no_channel', offer=m_offer, amount_msat=10000, relay=self.node['l'],
                     relay_address=f'{self.ip["l"]}:9735')
        # M5: W opens a channel to l
        self.wait('W opens to l', lambda: bool(self.w(
            'open_channel', f'{self.node["l"]}@{self.ip["l"]}:9735', str(Decimal(CHANNEL_SAT) / 100_000_000))),
            tries=15, delay=3)
        self.mine(6)
        self.wait('W-l channel open', lambda: sum(c['state'] == 'OPEN' for c in self.w('list_channels')) >= 2, tries=60)
        self.results['M7_with_l'] = dict(w=self.w('stand_om_state'), seen=self.features_seen())
        self.measure('M5_l_channel', offer=m_offer, amount_msat=10000, relay=self.node['l'])
        # M6: no relay left (a node W does not know is forced): the direct connection, step 4, to the node the offer is
        # addressed to — x's offer: x itself, or the introduction node of its path (not a peer of W either way)
        nobody = '02' + '11' * 32
        addrs = {self.node[k]: f'{self.ip[k]}:9735' for k in ('a', 'x')}
        x_offer = self.offer('x', 'amount=10000msat', 'description=Platurum stand: M6')
        self.results['M6_offer_decode'] = self.cln('a', 'decode', f'string={x_offer}')
        self.measure('M6_no_consent', offer=x_offer, amount_msat=10000, relay=nobody, addresses=addrs)
        self.measure('M6_consent', offer=x_offer, amount_msat=10000, relay=nobody, addresses=addrs, consent=True)
        self.results['M7_after'] = dict(w=self.w('stand_om_state'), seen=self.features_seen())
        # M8 (BR-630): r is a sample; p, whose only channel is W→p, decides
        self.m8('r')
        self.start_cln('p')
        self.wait('W opens to p', lambda: bool(self.w(
            'open_channel', f'{self.node["p"]}@{self.ip["p"]}:9735', str(Decimal(CHANNEL_SAT) / 100_000_000))),
            tries=15, delay=3)
        self.mine(6)
        self.wait('W-p channel open', lambda: sum(c['state'] == 'OPEN' for c in self.w('list_channels')) >= 3, tries=60)
        self.m8('p')

    def m8(self, short):
        """the introduction nodes a peer names in its offer's paths and in its invoice's paths; is W among them?"""
        offer = self.offer(short, 'amount=10000msat', f'description=Platurum stand: M8 {short}')
        dec = self.cln(short, 'decode', f'string={offer}')
        res = self.measure(f'M8_{short}_invoice', offer=offer, amount_msat=10000, relay=self.node[short])
        offer_intro = [p.get('first_node_id') or p.get('first_scid') for p in dec.get('offer_paths', [])]
        invoice_intro = res['check']['expected']['paths'] if res.get('check') else None
        w_named = self.node['w'] in offer_intro + (invoice_intro or [])
        self.results[f'M8_{short}'] = dict(offer=offer, offer_decode=dec, offer_paths_first=offer_intro,
                                           invoice_paths_first=invoice_intro, w_named=w_named)
        self.say(f'M8 {short}: offer paths {offer_intro}, invoice paths {invoice_intro}, W named: {w_named}')

    def collect_logs(self):
        for short in ('btc', 'ex', 'w', 'a', 'r', 'x', 'c', 'l', 'p'):
            p = self.docker('logs', self.name(short), check=False, timeout=60)
            if p.returncode == 0:
                with open(os.path.join(self.out, f'log-{short}.txt'), 'w') as f:
                    f.write(p.stdout)
                    f.write(p.stderr)
            log = os.path.join(self.work, short, 'log')
            if os.path.exists(log):
                with open(log, errors='replace') as src, open(os.path.join(self.out, f'cln-{short}.log'), 'w') as f:
                    f.write(src.read())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--run', required=True)
    ap.add_argument('--work', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--tree', required=True)
    a = ap.parse_args()
    signal.signal(signal.SIGTERM, _term)
    signal.signal(signal.SIGHUP, _term)
    os.makedirs(a.out, exist_ok=True)
    st = RequestStand(a)
    rc = 0
    try:
        st.up()
        if not st.m0():
            st.say('M0 FAILED: the answer did not reach W, which does not forward onion messages; stopping')
            rc = 3
        else:
            st.rest()
    except (StandError, subprocess.TimeoutExpired) as e:
        st.say(f'FAILED: {e}')
        rc = 2
    finally:
        try:
            info = st.cln('a', 'getinfo') if 'a' in st.node else {}
            with open(os.path.join(a.out, 'request.json'), 'w') as f:
                json.dump(dict(source=dict(stand='contrib/platurum/regtest-bolt12 request', cln_version=info.get('version'),
                                           cln_image=st.images['CLN_IMAGE'], lnd_image=st.images['LND_IMAGE'],
                                           recorded=datetime.datetime.now(datetime.timezone.utc).strftime(
                                               '%Y-%m-%dT%H:%M:%SZ'), nodes=st.node),
                               results=st.results), f, indent=1, ensure_ascii=False)
                f.write('\n')
            if st.fixture:
                with open(os.path.join(a.out, 'cln_invoices.json'), 'w') as f:
                    json.dump(dict(source=dict(stand='contrib/platurum/regtest-bolt12 request (M1)',
                                               run=os.path.basename(os.path.normpath(a.out)),
                                               cln_version=info.get('version'), cln_image=st.images['CLN_IMAGE'],
                                               network='regtest', wallet_key='wx.py STAND_LN_ROOTSEED'),
                                   invoices=st.fixture), f, indent=1, ensure_ascii=False)
                    f.write('\n')
            st.collect_logs()
        except Exception as e:
            st.say(f'evidence not fully written: {e!r}')
        finally:
            with open(os.path.join(a.out, 'stand.log'), 'w') as f:
                f.write('\n'.join(st.log_lines) + '\n')
            st.down()
    sys.exit(rc)


if __name__ == '__main__':
    main()
