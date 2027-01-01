"""Platurum (BR-459, track emu-money-1, plan v2 + re-check E11–E15): the money scenarios S5–S9 and the stand family Ф1
of the emulator harness, on the desktop (no emulator, no Docker).

Behaviour (the harness's modules run):
- TestSeedPick (C1, D8' + E14): the chooser takes the first drawn seed with no denylisted word; the denylist takes the
  words of `qsTr`, the text argument of `qsTranslate`, the whole first argument of `_()` (implicit concatenation,
  triple quotes, f-string constant parts) and both arguments of `ngettext`, and the extra texts (gossip aliases) —
  from a temporary tree written here, never the product's.
- TestHandover (C12, D3' + E11, E12): the address rewrite on a plain wallet JSON; the read-back's verdict on one channel
  (address set, peer, ctns mirrored with B); the sha256 tie of the verified file.
- TestHandoverOnRefFiles (C12 + E12, fix round 1): `verify()` on wallet files REF's code writes here — encrypted by the
  stand's own CLI command (storage AND keystore) it is verified; encrypted by `WalletStorage.set_password` alone it is
  refused.
- TestStandW1 (E11, fix round 1): the stand refuses a `w1` whose sha256 is not the one `f1.json` recorded.
- TestSeedGuard (D8', fix round 1): a word of the run's seed on a polled screen tree turns the session's verdict into
  an ERROR naming the item's class and index; screens without one leave it green.
- TestPeerSettled (C7, D4'(d) + E13): B's balance is read only on two agreeing quiet reads; counters at 0 with a ctn
  that still moves is not settled; a ctn that goes back is a harness error.
- TestF1Gates (C3, C4, C15): no provision after the unlock; the preconditions before install, after the start without
  the probe and before an LN scenario; every `wallet path` line of a boot names the regtest W1.
- TestEntryOrder (C10): entry.sh knows S1…S9 and runs them in the order of their numbers.
Linters (they read files as TEXT — labelled each):
- TestDenylistSourcesLinter (C2): the denylist built from THIS tree contains the BIP39 words the scenarios read or tap.
- TestStandLinter (C11): only stand.sh starts an Electrum daemon (B once, W1's CLI once) or restores W1 (once); the
  hand-over's steps run in a --network none container.
"""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EMU = os.path.join(ROOT, 'contrib', 'platurum', 'emulator')
sys.path.insert(0, EMU)
sys.path.insert(0, os.path.join(EMU, 'stand'))

import handover  # noqa: E402
import seedpick  # noqa: E402
from emutest import peer as peermod  # noqa: E402
from emutest.device import HarnessError, WifiReset  # noqa: E402

WORDLIST = os.path.join(ROOT, 'electrum', 'wordlist', 'english.txt')


def write(root, rel, text):
    p = os.path.join(root, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, 'w', encoding='utf-8') as f:
        f.write(text)


class TestSeedPick(unittest.TestCase):
    def test_c1_the_first_seed_without_a_denylisted_word(self):
        draws = iter(['zoo zoo wallet', 'open zoo zoo', 'zoo cable zoo', 'zoo zebra zoo', 'zoo zoo zoo'])
        got = seedpick.choose(lambda: next(draws), frozenset({'wallet', 'open', 'cable'}))
        self.assertEqual(('zoo zebra zoo', 4), got)

    def test_c1_the_bound_ends_in_failure(self):
        with self.assertRaises(RuntimeError):
            seedpick.choose(lambda: 'open open open', frozenset({'open'}), bound=3)

    def test_c2_every_source_form_feeds_the_denylist(self):
        wl = seedpick.load_wordlist(WORDLIST)
        with tempfile.TemporaryDirectory() as root:
            write(root, 'electrum/gui/qml/components_m3/A.qml',
                  "Item { text: qsTr('Cable ready'); t2: qsTranslate('Ctx', \"Fossil found\"); "
                  "t3: qsTranslate(\"Ctx\", 'Glove') }\n")
            write(root, 'electrum/gui/qml/qea.py',
                  "x = _('Hazard'\n      ' Jungle')\ny = _('''Kidney\n lizard''')\n"
                  "z = ngettext('Mammal {}', 'Napkin {}', n)\nw = _(f'Oyster {n} pencil')\nq = other('quantum')\n")
            write(root, 'electrum/core.py', "r = _('Rabbit')\n")
            got = seedpick.denylist(root, wl, ['Big Kestrel Mountain'])
        self.assertEqual({'cable', 'ready', 'fossil', 'found', 'glove', 'hazard', 'jungle', 'kidney', 'lizard',
                          'mammal', 'napkin', 'oyster', 'pencil', 'rabbit', 'mountain'}, set(got))


class TestDenylistSourcesLinter(unittest.TestCase):
    """linter: reads this tree's interface sources as text (through seedpick's extraction)"""

    # the BIP39 words of the labels the scenarios read or tap (S1–S9 and the runner's boot): «Open Wallet», «Pay…»,
    # «Receive», «Lightning», «Payment received», «Waiting for 1 payment», «Unlock», «Channels», «Open Channel», …
    LABEL_WORDS = {'open', 'wallet', 'pay', 'channel', 'payment', 'receive', 'amount', 'fee', 'search', 'node', 'name',
                   'history', 'yes', 'done', 'send'}

    def test_c2_the_labels_are_in_the_denylist(self):
        wl = seedpick.load_wordlist(WORDLIST)
        deny = seedpick.denylist(ROOT, wl)
        self.assertEqual(set(), (self.LABEL_WORDS & wl) - deny)


class TestHandover(unittest.TestCase):
    def db(self, addrs):
        return {'channels': {'ab' * 32: {'peer_network_addresses': dict(addrs), 'state': 'OPEN'}}}

    def test_c12_the_rewrite(self):
        got = {}
        for name, addrs in {'the CLI\'s address': {'127.0.0.1:9735': 1795550611},
                            'no stored address': {},
                            'another address left': {'127.0.0.1:9735': 1, '192.0.2.7:9735': 2}}.items():
            db = self.db(addrs)
            try:
                handover.rewrite_db(db)
                got[name] = sorted(db['channels']['ab' * 32]['peer_network_addresses'])
            except handover.HandoverError:
                got[name] = 'refused'
        self.assertEqual({'the CLI\'s address': ['10.0.2.2:9735'], 'no stored address': 'refused',
                          'another address left': 'refused'}, got)

    def test_c12_the_read_back_of_the_final_file(self):
        # BR-462 F6: the peer is given with its node id, and the handed file's node is compared with it
        w1 = '02' + 'aa' * 32
        bnode = '03' + 'bb' * 32
        peers = [{'node': bnode, 'port': 9735,
                  'channels': [{'remote_pubkey': w1, 'local_ctn': 3, 'remote_ctn': 4}]}]
        cases = {
            'as handed: 10.0.2.2, W1 local/remote = B remote/local': [(bnode, ['10.0.2.2:9735'], 4, 3)],
            'the original encrypted, the rewrite elsewhere': [(bnode, ['127.0.0.1:9735'], 4, 3)],
            'behind B': [(bnode, ['10.0.2.2:9735'], 3, 3)],
            'two channels': [(bnode, ['10.0.2.2:9735'], 4, 3)] * 2,
            'the node is not B\'s': [('03' + 'cc' * 32, ['10.0.2.2:9735'], 4, 3)],
        }
        got = {}
        for name, chans in cases.items():
            try:
                got[name] = handover.check_channels(chans, peers, w1)
            except handover.HandoverError as e:
                got[name] = 'refused'
        self.assertEqual({'as handed: 10.0.2.2, W1 local/remote = B remote/local': True,
                          'the original encrypted, the rewrite elsewhere': 'refused', 'behind B': 'refused',
                          'two channels': 'refused', 'the node is not B\'s': 'refused'}, got)


PW = '135791'                       # the stand's digits password (stand.sh PW, Stand.password)
# REF's own recorded regtest wallet with one OPEN channel (Electrum 4.6.0, seed version 60; tests/test_storage_upgrade)
LN_WALLET = os.path.join(ROOT, 'tests', 'test_storage_upgrade', 'client_4_6_0_with_unfulfilled_htlcs')


class TestHandoverOnRefFiles(unittest.TestCase):
    """C12 + E12 (fix round 1, review F2/MR3): handover.verify() and read_encrypted() on real files. The CLI's file is
    REF's recorded regtest channel wallet with the CLI's stored peer address; handover.rewrite moves it to 10.0.2.2; then
    once REF's CLI `password --encrypt_file true` (stand.sh's command: storage AND keystore), once
    `WalletStorage.set_password` alone (storage only) on REF's upgraded JSON."""

    def setUp(self):
        import asyncio
        from electrum import constants
        saved = constants.net
        self.addCleanup(setattr, constants, 'net', saved)                # read_encrypted sets regtest process-wide
        self.addCleanup(asyncio.set_event_loop_policy, None)             # and REF's loop policy
        constants.BitcoinRegtest.set_as_network()

    def make_files(self, tmp):
        from electrum.storage import StorageEncryptionVersion, WalletStorage
        from electrum.wallet_db import WalletDB
        with open(LN_WALLET, encoding='utf-8') as f:
            db = json.load(f)
        (ch,) = db['channels'].values()
        ch['peer_network_addresses'] = {'127.0.0.1:9735': 1795550611}    # as W1's CLI daemon stores B
        cli = os.path.join(tmp, 'cli-wallet')
        with open(cli, 'w', encoding='utf-8') as f:
            json.dump(db, f)
        plain = os.path.join(tmp, 'w1.plain')
        self.assertEqual(1, handover.rewrite(cli, plain))
        both = os.path.join(tmp, 'w1.both')
        with open(plain, 'rb') as f, open(both, 'wb') as g:
            g.write(f.read())
        r = subprocess.run([sys.executable, os.path.join(ROOT, 'run_electrum'), '--regtest', '-D',
                            os.path.join(tmp, 'd'), '--offline', '-w', both, 'password', '--password', '',
                            '--new_password', PW, '--encrypt_file', 'true'], capture_output=True, text=True,
                           timeout=300, cwd=tmp)
        self.assertEqual(0, r.returncode, r.stderr[-2000:])
        with open(plain, encoding='utf-8') as f:
            upgraded = WalletDB(f.read(), storage=None, upgrade=True).dump()
        storage_only = os.path.join(tmp, 'w1.storage-only')
        st = WalletStorage(storage_only)
        st.set_password(PW, StorageEncryptionVersion.USER_PASSWORD)
        st.write(upgraded)
        return both, storage_only

    def test_c12_e12_verify_on_files_written_by_ref(self):
        with tempfile.TemporaryDirectory() as tmp:
            both, storage_only = self.make_files(tmp)
            b_json = os.path.join(tmp, 'b-channels.json')
            with open(LN_WALLET, encoding='utf-8') as f:             # BR-462 F6: B is the recorded channel's node
                (rec,) = json.load(f)['channels'].values()
            with open(b_json, 'w', encoding='utf-8') as f:           # B's side of the recorded channel: ctns 4/4
                json.dump([{'node': rec['node_id'], 'port': 9735,
                            'channels': [{'remote_pubkey': W1_NODE, 'local_ctn': 4, 'remote_ctn': 4}]}], f)
            got = {}
            for n, (name, path) in enumerate({'storage and keystore (the CLI, as stand.sh)': both,
                                              'storage only (WalletStorage.set_password)': storage_only}.items()):
                out = os.path.join(tmp, f'{n}.sha256')
                with open(path, 'rb') as f:
                    sha = hashlib.sha256(f.read()).hexdigest()
                try:
                    handover.verify(path, PW, b_json, W1_NODE, out)
                    with open(out, encoding='utf-8') as f:
                        got[name] = ('verified', f.read() == sha + '\n')
                except handover.HandoverError as e:
                    got[name] = str(e)
        self.assertEqual({'storage and keystore (the CLI, as stand.sh)': ('verified', True),
                          'storage only (WalletStorage.set_password)':
                              "W1 is not encrypted as the stand encrypts it: "
                              "{'storage_encrypted_with_password': True, 'keystore_encrypted': False}"}, got)


class TestStandW1(unittest.TestCase):
    """E11 (fix round 1, review F2/MR1): the stand hands the app only the file the hand-over verified"""
    ABC_SHA256 = 'ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad'    # sha256(b'abc'), FIPS 180-2

    def stand_dir(self, work, w1):
        s = os.path.join(work, 'stand')
        os.makedirs(s, exist_ok=True)
        for name, body in {'w1-addresses.json': '["bcrt1qexample"]', 'w1-change.json': '[]',
                           'seed.txt': '"zebra hollow"',
                           'f1.json': json.dumps({'w1_sha256': self.ABC_SHA256, 'channel_point': 'aa:0',
                                                  'b_rpc': {'port': 1, 'user': 'stand', 'password': 'stand-b'}}),
                           'f6.json': '[]'}.items():
            write(s, name, body)
        with open(os.path.join(s, 'w1'), 'wb') as f:
            f.write(w1)
        return s

    def test_e11_w1_is_refused_unless_it_is_the_verified_file(self):
        from emutest.stand import Stand

        def outcome(f):
            try:
                return f()
            except HarnessError:
                return 'harness error'

        def replaced_after_the_start(work):
            s = Stand(work)
            with open(os.path.join(work, 'stand', 'w1'), 'wb') as f:
                f.write(b'abd')
            return s.w1()

        got = {}
        with tempfile.TemporaryDirectory() as work:
            self.stand_dir(work, b'abc')
            got['the verified file'] = outcome(lambda: Stand(work).w1())
        with tempfile.TemporaryDirectory() as work:
            self.stand_dir(work, b'abd')
            got['another file at the start'] = outcome(lambda: Stand(work).w1())
        with tempfile.TemporaryDirectory() as work:
            self.stand_dir(work, b'abc')
            got['replaced after the start'] = outcome(lambda: replaced_after_the_start(work))
        self.assertEqual({'the verified file': b'abc', 'another file at the start': 'harness error',
                          'replaced after the start': 'harness error'}, got)


class _Script:
    """B's replies in order (list_channels / list_peers …), and a clock that the sleeps advance"""

    def __init__(self, replies):
        self.replies = list(replies)
        self.t = 0.0
        self.calls = []

    def call(self, method, params, timeout):
        self.calls.append(method)
        r = self.replies.pop(0)
        return {'result': r}

    def sleep(self, s):
        self.t += s

    def clock(self):
        return self.t


def chan(local, lctn, rctn, unsettled=(0, 0), **kw):
    return [dict({'local_balance': local, 'local_ctn': lctn, 'remote_ctn': rctn, 'local_unsettled_sent': unsettled[0],
                  'remote_unsettled_sent': unsettled[1], 'state': 'OPEN', 'peer_state': 'GOOD'}, **kw)]


class TestPeerSettled(unittest.TestCase):
    def peer(self, replies):
        s = _Script(replies)
        return peermod.Peer(1, 'u', 'p', call=s.call, sleep=s.sleep, clock=s.clock), s

    def test_c7_two_quiet_agreeing_reads(self):
        p, s = self.peer([chan(500_000, 5, 5), chan(500_000, 5, 5)])
        self.assertEqual((500_000, 2), (p.balance_sat(), len(s.calls)))

    def test_c7_e13_counters_at_zero_and_a_moving_ctn_is_not_settled(self):
        # update_fulfill: the counters already 0, the balance not moved yet; the ctns move on the next read
        p, s = self.peer([chan(500_000, 5, 5), chan(550_000, 6, 6), chan(550_000, 7, 7), chan(550_000, 7, 7)])
        self.assertEqual((550_000, 4), (p.balance_sat(), len(s.calls)))

    def test_c7_an_htlc_in_flight_is_not_settled(self):
        p, s = self.peer([chan(500_000, 5, 5, (50_000, 0)), chan(500_000, 5, 5), chan(500_000, 5, 5)])
        self.assertEqual((500_000, 3), (p.balance_sat(), len(s.calls)))

    def test_c7_no_settle_within_the_bound_is_an_oracle_timeout(self):
        p, s = self.peer([chan(500_000, n, n) for n in range(100)])
        with self.assertRaises(peermod.OracleTimeout):
            p.balance_sat(bound=10)

    def test_v8_a_ctn_that_goes_back_is_a_harness_error(self):
        p, s = self.peer([chan(500_000, 7, 7), chan(500_000, 6, 7)])
        p.channel()
        with self.assertRaises(HarnessError):
            p.channel()


W1_NODE = '02' + 'aa' * 32


def _ctx(b_replies=(), *, alive=False, cli=False, unlocked=False, log=()):
    """a runner context built without __init__ (no device): its stand, B scripted, the app log given"""
    from emutest import runner
    c = runner.Ctx.__new__(runner.Ctx)
    s = _Script(b_replies)
    f1 = {'w1_node': W1_NODE, 'w1_rpc_port': 7711, 'channel_sat': 2_000_000, 'push_sat': 500_000}
    c.stand = types.SimpleNamespace(f1=f1, w1_daemon_alive=lambda: alive, cli_dir_present=lambda: cli,
                                    b=peermod.Peer(1, 'u', 'p', call=s.call, sleep=s.sleep, clock=s.clock))
    c.unlocked = unlocked
    c.dev = types.SimpleNamespace(pid=lambda: 7, app_log=lambda pid: list(log),
                                  force_stop=lambda: (_ for _ in ()).throw(AssertionError('force_stop reached')))
    return c


def _outcome(f):
    try:
        f()
        return 'passes'
    except HarnessError:
        return 'harness error'
    except AssertionError as e:
        return str(e)


class TestF1Gates(unittest.TestCase):
    OPEN = chan(500_000, 3, 3, capacity=2_000_000, remote_pubkey=W1_NODE)

    def test_c3_no_provision_after_the_unlock(self):
        got = {'before the unlock': _outcome(lambda: _ctx().provision()),
               'after the unlock': _outcome(lambda: _ctx(unlocked=True).provision())}
        self.assertEqual({'before the unlock': 'force_stop reached', 'after the unlock': 'harness error'}, got)

    def test_c4_before_install(self):
        peers_none, peers_w1 = [], [{'node_id': W1_NODE}]
        cases = {
            'as the stand leaves it': dict(b_replies=[peers_none, self.OPEN, self.OPEN]),
            'W1\'s CLI daemon answers': dict(alive=True),
            'the CLI dir is there': dict(cli=True),
            'B is connected to W1': dict(b_replies=[peers_w1]),
            'B\'s side is not the push': dict(b_replies=[peers_none] + [chan(499_000, 3, 3, capacity=2_000_000,
                                                                              remote_pubkey=W1_NODE)] * 2),
        }
        got = {k: _outcome(lambda kw=kw: _ctx(**kw).f1_before_install()) for k, kw in cases.items()}
        self.assertEqual({'as the stand leaves it': 'passes', 'W1\'s CLI daemon answers': 'harness error',
                          'the CLI dir is there': 'harness error', 'B is connected to W1': 'harness error',
                          'B\'s side is not the push': 'harness error'}, got)

    def test_c4_v10_after_the_start_without_the_probe(self):
        got = {'B never saw W1': _outcome(lambda: _ctx([[]]).f1_after_measure()),
               'W1 reached B': _outcome(lambda: _ctx([[{'node_id': W1_NODE}]]).f1_after_measure())}
        self.assertEqual({'B never saw W1': 'passes', 'W1 reached B': 'harness error'}, got)

    def test_c4_the_live_gate(self):
        live = [self.OPEN, [{'node_id': W1_NODE}]]
        dead = [chan(500_000, 3, 3, peer_state='DISCONNECTED'), []] * 60
        got = {'W1 connected, GOOD': _outcome(lambda: _ctx(live).ln_gate()),
               'never connected within the bound': _outcome(lambda: _ctx(dead).ln_gate())}
        self.assertEqual({'W1 connected, GOOD': 'passes', 'never connected within the bound': 'harness error'}, got)

    def test_c15_every_wallet_path_line_names_the_regtest_w1(self):
        base = '20261206T04 | INFO | storage.WalletStorage | wallet path /data/user/0/app.platurum.test.electrum/files/data'
        cases = {'the regtest copy': [base + '/regtest/wallets/w1'],
                 'the regtest copy twice': [base + '/regtest/wallets/w1'] * 2,
                 'the old second copy too': [base + '/regtest/wallets/w1', base + '/wallets/w1'],
                 'no wallet opened': ['20261206T04 | INFO | something else']}
        got = {k: _outcome(lambda log=log: _ctx(log=log).check_wallet_path()) for k, log in cases.items()}
        self.assertEqual({'the regtest copy': 'passes', 'the regtest copy twice': 'passes',
                          'the old second copy too': 'harness error', 'no wallet opened': 'harness error'}, got)


SEED = ['zebra', 'hollow', 'tiger', 'glimpse', 'orbit', 'velvet', 'canyon', 'mystery', 'pulse', 'harbor', 'ripple',
        'saddle']                                          # invented for this cell


class TestSeedGuard(unittest.TestCase):
    """D8' (fix round 1, review F2/MR2): runner.run() on screens polled through the real Ctx.tree(); the device's steps
    and the scenarios are stood in for, the verdict is the one run() builds"""

    def session(self, screens):
        from emutest import detectors, runner
        seen = {}

        class Ctx(runner.Ctx):
            def __init__(self, args):
                self.args, self.work, self.evidence = args, args.work, args.evidence
                self.stand = types.SimpleNamespace(seed_words=list(SEED))
                trees = [{'result': {'items': its}} for its in screens]
                self.probe = types.SimpleNamespace(tree=lambda: trees.pop(0))
                self.dev = types.SimpleNamespace(shell=lambda cmd, **kw: '14',
                                                 logcat_since=lambda t: [f'I/art: {detectors.CHECKJNI}'])
                self.faults, self.measure, self.options = {}, {}, {}
                self.unlocked, self.evidence_n = False, 0

            def f1_before_install(self, *a, **kw):
                pass
            install = measure_without_probe = f1_after_measure = provision = measure_after = f1_before_install
            f6_before_install = f6_after_measure = f1_before_install          # BR-462: Ф6's gates

            def write_verdict(self, v):
                seen['verdict'] = v
                return 'verdict captured'

        def smoke(ctx, sids):                     # a scenario polling every screen through the runner's tree()
            for _ in screens:
                ctx.tree()
            return [], []

        args = types.SimpleNamespace(work='/nonexistent', evidence='/nonexistent', target='smoke', scenarios=['S5'],
                                     run='r', ref='HEAD', apk='/a.apk', apk_sha256='0' * 64, emu_image='e',
                                     stand_image='s', harness_commit='c')
        with mock.patch.object(runner, 'Ctx', Ctx), mock.patch.object(runner, 'smoke', smoke), \
                mock.patch.object(runner, 'wifi_reset', lambda dev: WifiReset(True, 0, 0.0)):
            code = runner.run(args)
        v = seen['verdict']
        return v['result'], code, v['errors'], v['measurements']['seed_words_on_screens']

    def test_d8_a_seed_word_on_a_screen_is_a_verdict_error(self):
        label = {'class': 'QQuickText', 'text': 'Open Wallet', 'depth': 0}
        got = {
            'no seed word on any screen': self.session([[label], [label, {'class': 'M3Text', 'text': 'Payment received'}]]),
            'a seed word on two screens': self.session([
                [label],
                [label, {'class': 'M3Text', 'text': 'Tiger at 04:10'}],
                [{'class': 'QQuickTextField', 'text': '', 'placeholderText': 'canyon'}]]),
        }
        self.assertEqual({'no seed word on any screen': ('green', 0, [], 0),
                          'a seed word on two screens': (
                              'error', 3, ["a word of the run's seed on 2 screen(s), first at item 1 (M3Text): the "
                                           "stand's denylist misses a word the app shows"], 2)}, got)


class TestProvisionedConfig(unittest.TestCase):
    def test_c14_e2_the_fee_policy_reads_back_through_simple_config(self):
        from emutest import runner
        from electrum.simple_config import SimpleConfig
        c = runner.Ctx.__new__(runner.Ctx)
        c.unlocked = False
        put = {}
        c.dev = types.SimpleNamespace(force_stop=lambda: None, runas=lambda cmd, **kw: b'',
                                      put=lambda rel, data: put.__setitem__(rel, data))
        c.stand = types.SimpleNamespace(w1=lambda: b'w1 bytes', file=lambda name: b'gossip')
        c.provision()
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, 'regtest'))
            with open(os.path.join(tmp, 'regtest', 'config'), 'wb') as f:
                f.write(put['files/data/regtest/config'])
            cfg = SimpleConfig({'electrum_path': tmp, 'regtest': True})
            got = (cfg.FEE_POLICY, sorted(k for k in put if 'wallets' in k), cfg.PLATURUM_UNUSED_APP_CARD_SEEN)
        # BR-454 note (6): the card about pausing the app counts as seen, so its dot never stands for the backup's
        self.assertEqual(('feerate:5000', ['files/data/regtest/wallets/w1'], True), got)


class TestStandLinter(unittest.TestCase):
    """linter: reads the harness's shell files as text"""

    def files(self):
        out = {}
        for dirpath, _d, names in os.walk(EMU):
            for n in names:
                if n.endswith(('.sh', '.py')) and '__pycache__' not in dirpath:
                    with open(os.path.join(dirpath, n), encoding='utf-8') as f:
                        out[os.path.relpath(os.path.join(dirpath, n), EMU)] = f.read()
        return out

    def test_c11_daemons_restore_and_the_offline_hand_over(self):
        import re
        files = self.files()
        daemons = {k: re.findall(r'run_electrum --regtest -D (/work/[\w$]+) daemon', v) for k, v in files.items()}
        restores = {k: len(re.findall(r'\brestore\b \\?"', v)) for k, v in files.items()}
        stand = files['stand.sh']
        handover = stand[stand.index('pemu-$RUN-handover'):]
        at = stand.index('pemu-$RUN-handover')
        handover_line = stand[stand.rindex('\n', 0, at):stand.index('\n', at)]
        got = {'daemons': {k: v for k, v in daemons.items() if v},
               'restores': {k: v for k, v in restores.items() if v},
               'hand-over container': ('OFFLINE' in handover_line or '--network none' in handover_line,
                                       'handover.py rewrite' in handover and 'handover.py verify' in handover)}
        self.assertEqual({'daemons': {'stand.sh': ['/work/b', '/work/cli', '/work/c$i']}, 'restores': {'stand.sh': 1},
                          'hand-over container': (True, True)}, got)


def recorded(name):
    with open(os.path.join(EMU, 'fixtures', name), encoding='utf-8') as f:
        return f.read()


class TestAndroidParsers(unittest.TestCase):
    """C5, C6 (lens 1.9): the parsers on dumps RECORDED on the emulator by this track's dev session (06.12)"""

    def test_c5_notifications_of_the_app(self):
        from emutest import android
        got = [(n['id'], n['text'], n['when']) for n in
               android.notifications(recorded('s9-notification.dumpsys.txt'), 'app.platurum.test.electrum')]
        self.assertEqual([(2147483647, None, 1796529443626), (101, 'Payment received: 210 sat', 1796529826871),
                          (100, 'Payment received: 120 sat', 1796529707044),
                          (0, 'New transaction: sent 50 800 sat', 1796529363553)], got)

    def test_c5_other_packages_are_left_out(self):
        from emutest import android
        every = android.notifications(recorded('s9-notification.dumpsys.txt'))
        self.assertEqual((5, ['android']), (len(every), sorted({n['pkg'] for n in every} - {'app.platurum.test.electrum'})))

    def test_c6_process_state(self):
        from emutest import android
        got = {k: android.process_state(recorded(f's8-process-{k}.dumpsys.txt')) for k in ('front', 'away')}
        self.assertEqual({'front': {'procstate': 2, 'frozen': False}, 'away': {'procstate': 15, 'frozen': False}}, got)


def _scenario(sid):
    from emutest import runner
    return runner.load_scenario(sid)


class TestScenarioOracles(unittest.TestCase):
    """C7–C9: each named check of S5–S9 judged on the values its oracle answers (D13: an answered value is an
    assertion — red or green — never a timeout)"""

    def outcome(self, check):
        return ('green' if check.ok else 'red', check.kind)

    def test_c9_s5_the_newest_recent_row(self):
        s5 = _scenario('S5')
        # texts as the device showed them (06.12): «Unconfirmed [20 sat/vB, 0.00 vMB]», «Lightning · 04:10»
        got = {k: self.outcome(s5.judge(rows)) for k, rows in {
            'the stand\'s payment on top, unconfirmed': [('+123 456', ['Unconfirmed [20 sat/vB, 0.00 vMB]', '+123 456']),
                                                         ('+120', [])],
            'an earlier run\'s +123 456 on top, confirmed (the fault after a restart)':
                [('+123 456', ['06.12 · 05:30', '+123 456']), ('+120', [])],
            'an older row on top (the fault)': [('+120', ['Lightning · 04:10', '+120']), ('+210', [])],
            'a tenth': [('+12 345', ['Unconfirmed [20 sat/vB, 0.00 vMB]'])], 'no row at all': []}.items()}
        self.assertEqual({'the stand\'s payment on top, unconfirmed': ('green', 'assert'),
                          'an earlier run\'s +123 456 on top, confirmed (the fault after a restart)': ('red', 'assert'),
                          'an older row on top (the fault)': ('red', 'assert'), 'a tenth': ('red', 'assert'),
                          'no row at all': ('red', 'assert')}, got)

    def test_c9_s6_the_output_to_the_payee(self):
        s6 = _scenario('S6')
        got = {k: self.outcome(s6.judge(new, paid)) for k, (new, paid) in {
            'one tx, 50 000 to the payee': (['t1'], [50_000]), 'half (the fault)': (['t1'], [25_000]),
            'two txs': (['t1', 't2'], [50_000]), 'paid twice in one tx': (['t1'], [50_000, 50_000])}.items()}
        self.assertEqual({'one tx, 50 000 to the payee': ('green', 'assert'), 'half (the fault)': ('red', 'assert'),
                          'two txs': ('red', 'assert'), 'paid twice in one tx': ('red', 'assert')}, got)

    def test_c7_s7_b_paid(self):
        s7 = _scenario('S7')
        got = {k: self.outcome(s7.judge(*a)) for k, a in {
            'paid, +50 000': (3, 500_000, 550_000), 'unpaid (the fault)': (0, 500_000, 500_000),
            'paid, balance read too early': (3, 500_000, 500_000), 'paid, +49 999': (3, 500_000, 549_999)}.items()}
        self.assertEqual({'paid, +50 000': ('green', 'assert'), 'unpaid (the fault)': ('red', 'assert'),
                          'paid, balance read too early': ('red', 'assert'), 'paid, +49 999': ('red', 'assert')}, got)

    def test_s7_one_press_whatever_the_app_answers(self):
        """BR-467 (track keyboard-tap-104): S7 presses Pay... ONCE — an unanswered press is never repeated (the re-press
        of 06.12 hid a «Close Platurum?» the harness had left open); the popups open at the press are returned"""
        s7 = _scenario('S7')

        def run(answers, covers=0, popup=False):
            """answers: per press, whether the app logs «About to pay lightning invoice» after it"""
            seq = list(answers)
            log = []
            item = {'class': 'QQuickText', 'text': 'Pay...', 'depth': 0, 'rect': [16, 714, 379, 56]}
            # the in-app notification as the device showed it (06.12): a text at [32, 723, 347, 19]
            note = {'class': 'M3Text', 'text': 'New transaction: sent 50 756 sat', 'depth': 0, 'rect': [32, 723, 347, 19]}
            # the dialog as the probe saw it (08.12, fixtures/s7-close-app.trees.json): its item carries the title
            dialog = {'class': 'QQuickPopupItem', 'title': 'Close Platurum?', 'depth': 0, 'opacity': 1.0,
                      'rect': [24.5, 385, 363, 144]}
            page = [item, dialog] if popup else [item]
            trees = [[item, note]] * covers
            presses = []

            def tap(it):
                presses.append(it['text'])
                if seq and seq.pop(0):
                    log.append('20261206T09 | W | gui.qml.qeapp | About to pay lightning invoice')
            ctx = types.SimpleNamespace(tree=lambda: trees.pop(0) if trees else list(page), tap_item=tap,
                                        dev=types.SimpleNamespace(pid=lambda: 7, app_log=lambda pid: list(log)))
            try:
                with mock.patch.object(s7.time, 'sleep', lambda s: None):
                    return s7.press_pay(ctx), presses
            except HarnessError:
                return 'harness error', presses
        got = {'answered at once': run([True]),
               'unanswered': run([False, True]),
               'covered for a while, then answered': run([True], covers=6),
               'covered beyond the bound': run([True], covers=100),
               'a dialog open over the page': run([False], popup=True)}
        self.assertEqual({'answered at once': (([], True), ['Pay...']),
                          'unanswered': (([], False), ['Pay...']),
                          'covered for a while, then answered': (([], True), ['Pay...']),
                          'covered beyond the bound': ('harness error', []),
                          'a dialog open over the page': ((['Close Platurum?'], False), ['Pay...'])}, got)

    def test_s7_no_modal(self):
        s7 = _scenario('S7')
        got = {k: self.outcome(s7.judge_no_modal(v)) for k, v in {
            'none': [], 'the dialog the harness left (the fault)': ['Close Platurum?'], 'any popup': ['']}.items()}
        self.assertEqual({'none': ('green', 'assert'), 'the dialog the harness left (the fault)': ('red', 'assert'),
                          'any popup': ('red', 'assert')}, got)

    def test_c8_s8_paid_away(self):
        s8 = _scenario('S8')
        got = {k: self.outcome(s8.judge(*a)) for k, a in {
            'success, −120': (True, 500_000, 499_880), 'failure (the fault)': (False, 500_000, 500_000),
            'success, nothing moved': (True, 500_000, 500_000), 'success, −121': (True, 500_000, 499_879)}.items()}
        self.assertEqual({'success, −120': ('green', 'assert'), 'failure (the fault)': ('red', 'assert'),
                          'success, nothing moved': ('red', 'assert'), 'success, −121': ('red', 'assert')}, got)

    def test_c8_s9_the_notification_posted_after_the_payment(self):
        from emutest import android
        s9 = _scenario('S9')
        seen = android.notifications(recorded('s9-notification.dumpsys.txt'), 'app.platurum.test.electrum')
        got = {k: self.outcome(s9.judge(notes, since)) for k, (notes, since) in {
            'the recorded shade, the payment just before': (seen, 1796529826000),
            'the same shade, the payment after its post (stale)': (seen, 1796529827000),
            'S8\'s 120 only': ([n for n in seen if n['text'] != 'Payment received: 210 sat'], 1796529700000),
            'an empty shade (the fault)': ([], 1796529826000)}.items()}
        self.assertEqual({'the recorded shade, the payment just before': ('green', 'assert'),
                          'the same shade, the payment after its post (stale)': ('red', 'assert'),
                          'S8\'s 120 only': ('red', 'assert'), 'an empty shade (the fault)': ('red', 'assert')}, got)


class TestBackHome(unittest.TestCase):
    """BR-467 (track keyboard-tap-104): away.back_home never presses Back on a page that is closing by itself, and a
    «Close Platurum?» left on Home is answered «No». The popups read on the probe's trees recorded on the device"""

    def setUp(self):
        from emutest import away
        self.away = away
        with open(os.path.join(EMU, 'fixtures', 's7-close-app.trees.json'), encoding='utf-8') as f:
            self.rec = json.load(f)

    def test_open_popups_on_the_recorded_trees(self):
        got = {k: self.away.open_popups(self.rec[k]) for k in ('before', 'second')}
        # what the screen showed (screenshot s13-c-after-s6-tap-before.png of 08.12): the dialog, then none
        self.assertEqual({'before': ['Close Platurum?'], 'second': []}, got)

    def ctx(self, trees):
        """a context whose tree() walks `trees` (the last one stays); records the keys and the taps"""
        rec = {'keys': [], 'taps': []}
        state = {'trees': list(trees)}

        def tree():
            return state['trees'].pop(0) if len(state['trees']) > 1 else state['trees'][0]

        def wait_for(pred, timeout, step=1.0):
            for _ in range(int(timeout / step) + 1):
                v = pred(tree())
                if v:
                    return v
            return None

        def tap(it):
            rec['taps'].append((it.get('text'), it['rect']))
            if state['trees'] and any('QQuickPopupItem' in x.get('class', '') for x in state['trees'][0]):
                state['trees'] = [[x for x in self.rec['second']] + [self.home]]
        ctx = types.SimpleNamespace(tree=tree, wait_for=wait_for, tap_item=tap, measure={},
                                    dev=types.SimpleNamespace(keyevent=lambda k: rec['keys'].append(k)))
        return ctx, rec

    home = {'class': 'M3HomePart', 'name': 'homePartOnchain', 'depth': 0, 'rect': [0, 100, 411, 200]}

    def run_back_home(self, trees):
        ctx, rec = self.ctx(trees)
        with mock.patch.object(self.away.time, 'sleep', lambda s: None):
            try:
                self.away.back_home(ctx)
                out = 'home'
            except HarnessError:
                out = 'harness error'
        return out, rec['keys'], rec['taps'], ctx.measure.get('close_app_dismissed', 0)

    def test_back_home(self):
        page = [{'class': 'QQuickText', 'text': 'Pay...', 'depth': 0, 'rect': [188, 780, 34, 19]}]
        on_home_with_dialog = self.rec['before'] + [self.home]
        got = {
            'home at once': self.run_back_home([[self.home]]),
            # the invoice page closes itself a second after the broadcast: no Back for it
            'a page closing by itself': self.run_back_home([page, page, [self.home]]),
            'a page that stays': self.run_back_home([page] * 8 + [[self.home]]),
            'home under a left «Close Platurum?»': self.run_back_home([on_home_with_dialog]),
            'never home': self.run_back_home([page]),
        }
        # the dialog's own «No»: its innermost text in the recorded tree (item 105, inside the button [235.5, 465, 64, 48])
        no = ('No', [258.48, 479.5, 18.05, 19.0])
        self.assertEqual({'home at once': ('home', [], [], 0),
                          'a page closing by itself': ('home', [], [], 0),
                          'a page that stays': ('home', ['4'], [], 0),
                          'home under a left «Close Platurum?»': ('home', [], [no], 1),
                          'never home': ('harness error', ['4'] * 4, [], 0)}, got)


class TestEntryOrder(unittest.TestCase):
    """the sessions of a smoke as entry.sh gets them (`emu.py sessions`, BR-553): this tree's division, and ONLY= in the
    order of the scenarios' numbers whatever its own order"""

    def scenarios(self, only):
        r = subprocess.run([sys.executable, '-I', '-B', os.path.join(EMU, 'emu.py'), 'sessions', '--only', only],
                           capture_output=True, text=True, timeout=30)
        return r.stdout.splitlines() if r.returncode == 0 else f'exit {r.returncode}: {r.stderr.strip()}'

    def test_c10_known_and_in_number_order(self):
        got = {o: self.scenarios(o) for o in ('', 'S9,S1,S5', 'S6 S6 S2', 'S16,S2,S13')}
        self.assertEqual({'': ['S1 S2 S3 S4 S5 S6 S7 S8 S9 S10 S11 S12', 'S13 S14 S15 S16 S17 S18 S19 S20', 'S21 S22 S23 S33',
                               'S24', 'S25', 'S26', 'S27', 'S28', 'S29', 'S30 S31 S32', 'S34', 'S35',
                               'S36 S37 S38 S39 S40', 'S41'],   # BR-618 (track amount-btc): S24 stands alone; BR-632:
                               # S25 too; BR-644: S26 too; BR-654 (track labels): S27 too; BR-704: S28 too; BR-679: S29 too;
                               # BR-732: S30–S32 together, S33 after S21–S23; BR-747: S34 alone; BR-738: S35 alone;
                               # BR-819, BR-820: S36–S40 together; BR-871: S41 alone
                          'S9,S1,S5': ['S1 S5 S9'], 'S6 S6 S2': ['S2 S6'], 'S16,S2,S13': ['S2', 'S13 S16']}, got)


if __name__ == '__main__':
    unittest.main()
