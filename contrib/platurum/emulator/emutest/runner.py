"""The runner inside the emulator container: install, provision, boot, the scenarios, `prove`, the verdict.

Order of one session (plan v1 §4 + plan check E13, E19): install → provision → start → probe → calibrate → per scenario
[overlay → cache wipe → start → `loaded` = overlay] → checks → [revert → sha verified → `loaded` = the shipped .pyc] →
detectors over the scenario's window → verdict.
"""
import importlib.util
import json
import os
import re
import shutil
import time
import traceback

from . import detectors, redact, verdict
from .device import (APP_DIR, DATA_DIR, PKG, Device, HarnessError, Mapper, Probe, center, find, items,
                     wifi_reset, wifi_route_ok)
from .faults import sha256
from .stand import Stand

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # contrib/platurum/emulator (/harness)
WALLET = 'w1'
FEE_POLICY = 'feerate:5000'      # 5 sat/vB (fee_policy.py FEERATE_STATIC_VALUES): S6's rate, no slider touches (D9')
DATA_ABS = f'/data/user/0/{PKG}/{DATA_DIR}'


class Check:
    """one check's outcome. kind: 'assert' (a value compared — the only red a proof accepts), 'missing' (an element
    not found), 'timeout'"""

    def __init__(self, cid, ok, message='', kind='assert', diagnostic=False):
        self.id, self.ok, self.message, self.kind, self.diagnostic = cid, ok, message, kind, diagnostic
        self.evidence = None

    def as_dict(self):
        d = {'id': self.id, 'status': 'green' if self.ok else 'red', 'kind': self.kind, 'diagnostic': self.diagnostic}
        if self.message:
            d['message'] = self.message
        if self.evidence:
            d['evidence'] = self.evidence
        return d


def load_scenario(sid: str):
    path = os.path.join(HERE, 'scenarios', f'{sid.lower()}.py')
    spec = importlib.util.spec_from_file_location(f'scenario_{sid.lower()}', path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def module_name(target: str) -> str:
    return target[:-3].replace('/', '.')


class Ctx:
    def __init__(self, args):
        self.args = args
        self.work = args.work
        self.evidence = args.evidence
        self.raw = os.path.join(self.work, 'raw')       # /dev/shm: the probe's raw replies never reach the disk (E5)
        self.dev = Device(self.raw, os.path.join(self.work, 'logcat.txt'))
        self.probe = Probe(self.dev)
        self.stand = Stand(self.work)
        self.mapper = None
        self.options = {}                                # a harness fault's effect during one run
        self.allowlist_lines = open(os.path.join(HERE, 'allowlist.txt'), encoding='utf-8').read().split('\n')
        with open(os.path.join(self.work, 'faults', 'index.json'), encoding='utf-8') as f:
            self.faults = json.load(f)
        self.wordlist = redact.load_wordlist(os.path.join(self.work, 'ref', 'electrum', 'wordlist', 'english.txt'))
        self.app_pid = None
        self.unlocked = False                            # W1 unlocked once in this session: no provision after it (V4)
        self.measure = {}                                # the V-questions' measurements of this session
        self.last_teardown = None                        # BR-462 F5: B's settlement after the last scenario, if it failed
        self.evidence_n = 0

    # --- allowlist (a harness fault may append to the run's copy) ---
    def allowlist(self):
        extra = [self.options['allowlist_append']] if 'allowlist_append' in self.options else []
        return detectors.load_allowlist(self.allowlist_lines + extra)

    # --- the app ---
    def install(self):
        self.dev.adb('install', '-r', self.args.apk, timeout=300)
        self.dev.shell(f'pm grant {PKG} android.permission.POST_NOTIFICATIONS', check=False)

    def measure_without_probe(self):
        """one start with the probe's key ABSENT (V9 on the device: the gate refuses and says so; V11: whether Qt writes
        a QML disk cache when the probe does not switch it off)"""
        self.provision(testkit=False)
        self.dev.start()
        time.sleep(25)
        pid = self.dev.pid()
        log = '\n'.join(self.dev.app_log(pid)) if pid else ''
        q = self.dev.runas('find . -name "*.qmlc" -o -name "*.jsc" | wc -l', check=False)
        self.measure['V9_gate_refusal_logged'] = 'testkit refused: platurum_testkit is not True' in log
        self.measure['V9_probe_dir_created'] = self.dev.exists(f'{DATA_DIR}/testkit')
        self.measure['V11_qmlc_jsc_files_without_probe'] = int(q.strip() or b'0')
        where = self.dev.runas('find . \\( -name "*.qmlc" -o -name "*.jsc" \\) -exec dirname {} \\; | sort | uniq -c',
                               check=False)
        self.measure['V11_where_without_probe'] = where.decode(errors='replace').strip().split('\n')[:5]
        self.dev.force_stop()
        self.measure['V11_wipe_after_run_without_probe'] = self.dev.wipe_caches()
        q = self.dev.runas('find . -name "*.qmlc" -o -name "*.jsc" | wc -l', check=False)
        self.measure['V11_qmlc_jsc_files_after_that_wipe'] = int(q.strip() or b'0')

    def provision(self, testkit=True):
        """the regtest config (with the probe's key) and W1, as track crash-v56-426's app-push.sh put them; never
        android_always_allow_screenshots (plan check E5). BR-459: never after W1 was unlocked in this session — the app
        then owns the channel, and the stand's file is an older state (plan v2 §2 V4); ONE copy of W1, the regtest one
        the app opens (D12); the fee policy as a nested key, the form SimpleConfig reads (E2: 5 sat/vB for S6)"""
        if getattr(self, 'unlocked', False):
            raise HarnessError('provision after W1 was unlocked: the app owns the channel, the stand\'s W1 is older')
        self.dev.force_stop()
        self.dev.runas(f'mkdir -p {DATA_DIR}/wallets {DATA_DIR}/regtest/wallets')
        config = {'regtest': True, 'server': '10.0.2.2:51001:t', 'oneserver': True, 'auto_connect': False,
                  'config_version': 3, 'platurum_terms_of_use_accepted': 1, 'use_exchange_rate': False,
                  'use_gossip': True, 'fee_policy': {'default': FEE_POLICY},
                  # BR-454 note (6): the card about pausing the app (BR-539) counts as seen, so the only dot the Channels tab
                  # can show is the channel backup's
                  'platurum_unused_app_card_seen': True,
                  'current_wallet': f'{DATA_ABS}/regtest/wallets/{WALLET}'}
        if testkit:
            config['platurum_testkit'] = True
        body = json.dumps(config).encode()
        self.dev.put(f'{DATA_DIR}/config', body)
        self.dev.put(f'{DATA_DIR}/regtest/config', body)
        w1 = self.stand.w1()          # the verified hand-over file (E11); put() checks the device copy's sha256
        self.dev.put(f'{DATA_DIR}/regtest/wallets/{WALLET}', w1)
        # the gossip map in both places: the app's network reads files/data/gossip_db (measured by track channel-window
        # and again here, session 8: «0 nodes» with the regtest path alone)
        self.dev.put(f'{DATA_DIR}/regtest/gossip_db', self.stand.file('gossip_db'))
        self.dev.put(f'{DATA_DIR}/gossip_db', self.stand.file('gossip_db'))
        self.dev.runas(f'chmod 600 {DATA_DIR}/config {DATA_DIR}/regtest/config {DATA_DIR}/regtest/wallets/{WALLET}')

    def tree(self):
        its = items(self.probe.tree())
        self.count_seed_words(its)
        return its

    def count_seed_words(self, its):
        """D8': a single word of the run's seed on a screen (it would mask a label and drop a screenshot); counted per
        tree, the first one kept by the item's class and index, never the word"""
        seed = {w.lower() for w in self.stand.seed_words}
        for i, it in enumerate(its):
            for k in ('text', 'displayText', 'placeholderText', 'title'):
                if any(w.lower() in seed for w in re.findall(r'[A-Za-z]+', it.get(k) or '')):
                    if not getattr(self, 'seed_hits', None):
                        self.seed_hits = {'trees': 0, 'first': {'class': it.get('class'), 'index': i}}
                    self.seed_hits['trees'] += 1
                    return

    def wait_for(self, pred, timeout, step=1.0):
        """polls the tree until pred(items) returns a truthy value; returns it, or None at the deadline"""
        t0 = time.time()
        while True:
            its = self.tree()
            v = pred(its)
            if v:
                return v
            if time.time() - t0 > timeout:
                return None
            time.sleep(step)

    def tap_item(self, it):
        x, y = self.mapper.physical(*center(it))
        self.dev.tap(x, y)

    def calibrate(self, it):
        """one tap on an inert item: the probe's tap log gives where it landed in the scene (plan v1 P3, V5)"""
        before = self.probe.call('taps', since=0)['result']['count']
        want = center(it)
        self.tap_item(it)
        t0 = time.time()
        while time.time() - t0 < 10:
            got = self.probe.call('taps', since=before)['result']['taps']
            if got:
                dx, dy = got[0]['x'] - want[0], got[0]['y'] - want[1]
                self.mapper.dx -= dx * self.mapper.dpr
                self.mapper.dy -= dy * self.mapper.dpr
                self.measure['V5'] = {'window': [self.mapper.x, self.mapper.y], 'dpr': self.mapper.dpr,
                                      'scene_offset_of_a_tap': [round(dx, 2), round(dy, 2)]}
                return
            time.sleep(0.5)
        raise HarnessError('calibration: the probe saw no tap')

    def start_app(self, py_targets=()):
        """stop, wipe the caches, start, wait for the probe (plan v1 P4); the wipes' counts are kept (E12, V11, V12)"""
        self.dev.force_stop()
        wiped = self.dev.wipe_caches(py_targets)
        self.app_pid = self.dev.start()
        hello = self.probe.wait_ready()['result']
        self.measure.setdefault('wipes', []).append({'py_targets': list(py_targets), 'removed': wiped,
                                                     'qml_disk_cache_disabled_by_probe': hello.get('qml_disk_cache_disabled')})
        return hello, wiped

    def measure_after(self):
        """the cheap V-questions of inventory §2.10, once per session"""
        m = self.measure
        m['V11_qmlcache_files_now'] = self.dev.qml_cache_files()
        # the app writes only under its data dir: no .qmlc/.jsc anywhere there = no QML disk cache that could serve old code
        q = self.dev.runas('find . -name "*.qmlc" -o -name "*.jsc" | wc -l', check=False)
        m['V11_qmlc_jsc_files_in_app_data'] = int(q.strip() or b'0')
        pyc = self.dev.runas(f'find {APP_DIR} -path "*__pycache__*" -name "*.pyc" | wc -l', check=False)
        m['V12_pycache_files_now'] = int((pyc.strip() or b'0'))
        m['V8_abilist'] = self.dev.shell('getprop ro.product.cpu.abilist', check=False).strip()
        m['V8_ndk_translation'] = self.dev.shell('getprop ro.dalvik.vm.native.bridge', check=False).strip()
        n = self.dev.shell('dumpsys notification --noredact', check=False)
        m['V6_noredact'] = {'android.title lines': n.count('android.title='), 'android.text lines': n.count('android.text=')}

    def boot(self, py_targets=()):
        """the app started and W1 unlocked; returns (hello, wiped)"""
        hello, wiped = self.start_app(py_targets)
        dialog = self.wait_for(lambda its: find(its, text='Open Wallet') or find(its, text='Not loaded'), 90)
        if not dialog:
            raise HarnessError('boot: neither the «Open Wallet» dialog nor the wallet list in 90 s')
        its = self.tree()
        if not find(its, text='Open Wallet'):
            # the list of wallets (a dialog closed earlier): open W1 from it
            if self.mapper is None:
                raise HarnessError('boot: the wallet list before any calibration')
            w1 = [i for i in find(its, text=WALLET) if 'M3ListItem' in its[i]['class']]
            if not w1:
                raise HarnessError('boot: W1 is not in the wallet list')
            self.tap_item(its[w1[0]])
            if not self.wait_for(lambda its: find(its, text='Open Wallet'), 20):
                raise HarnessError('boot: no «Open Wallet» dialog after a tap on W1')
        its = self.tree()
        w = self.probe.call('hello')['result']['window']
        if self.mapper is None:
            self.mapper = Mapper(w)
            # an inert text in the MIDDLE of the dialog: an uncalibrated tap misses by the status bar (measured: ~49
            # scene px up), and a miss above the dialog's title closes it
            notice = [i for i, it in enumerate(its) if 'password' in (it.get('text') or '').lower()
                      and len(it.get('text') or '') > 12]
            if not notice:
                raise HarnessError('boot: no notice text in the «Open Wallet» dialog to calibrate on')
            self.calibrate(its[notice[0]])
        for attempt in range(2):
            self.type_password()
            its = self.tree()
            unlock = [i for i in find(its, text='Unlock') if its[i].get('enabled', True)]
            if not unlock:
                raise HarnessError('boot: no enabled Unlock button')
            self.tap_item(its[unlock[-1]])
            def outcome(its):
                if find(its, name='homePartOnchain'):
                    return ['home']
                if find(its, text='Invalid Password'):
                    return ['invalid']
                return None
            got = self.wait_for(outcome, 90)
            if got == ['home']:
                self.unlocked = True
                self.check_wallet_path()
                return hello, wiped
            if got == ['invalid']:
                self.measure.setdefault('unlock_invalid_password', 0)
                self.measure['unlock_invalid_password'] += 1
                continue
            raise HarnessError('boot: Home did not appear in 90 s after Unlock')
        raise HarnessError('boot: «Invalid Password» twice (the digits typed through adb did not arrive whole)')

    def check_wallet_path(self):
        """D12 + N2: every `wallet path …` line of this boot (storage.py) names the regtest copy, at least one"""
        lines = [l for l in self.dev.app_log(self.dev.pid() or 0) if 'wallet path ' in l]
        bad = [l for l in lines if not l.rstrip().endswith(f'/regtest/wallets/{WALLET}')]
        if not lines or bad:
            raise HarnessError(f'boot: the app opened {"no wallet" if not lines else "another path"} '
                               f'({len(lines)} wallet path lines, {len(bad)} not the regtest W1)')

    # --- Ф1 (BR-459, plan v2 D3', D4') ---
    def f1_before_install(self):
        """D4'(a): the CLI copy of W1 can no longer act, and B holds the channel the stand made"""
        st = self.stand
        if st.w1_daemon_alive():
            raise HarnessError(f'Ф1: W1\'s CLI daemon still answers on port {st.f1["w1_rpc_port"]}')
        if st.cli_dir_present():
            raise HarnessError('Ф1: the CLI copy\'s data dir (stand/cli) is still there')
        if st.b.has_peer(st.f1['w1_node']):
            raise HarnessError('Ф1: B is connected to W1 before the app runs (a live CLI copy)')
        c = st.b.settled()
        want = ('OPEN', st.f1['channel_sat'], st.f1['push_sat'], st.f1['w1_node'])
        got = (c['state'], c['capacity'], c['local_balance'], c['remote_pubkey'])
        if got != want:
            raise HarnessError(f'Ф1: B\'s channel is not the stand\'s: state/capacity/B side/peer {got[:3]}, expected {want[:3]}')

    def f1_after_measure(self):
        """D4'(b) (V10): the start without the probe left W1 locked: B never saw it"""
        if self.stand.b.has_peer(self.stand.f1['w1_node']):
            raise HarnessError('Ф1: W1 reached B while the app ran without the probe (the wallet was not locked)')

    # --- Ф6 (BR-462, plan v2 D1 and its lens-8 table) ---
    def f6_before_install(self):
        """the CLI copy of W1 reached no Ci, and each Ci holds its ONE channel at the stand's point, OPEN, at the state
        the stand left (its ctn after the revoking payment) — nothing moved a Ф6 channel between the stand and the app"""
        st = self.stand
        for e in st.f6:
            c = st.c[e['i']]
            if c.has_peer(st.f1['w1_node']):
                raise HarnessError(f'Ф6: C{e["i"]} is connected to W1 before the app runs (a live CLI copy)')
            ch = c.settled()
            got = (ch['state'], ch['capacity'], ch['local_ctn'], ch['remote_pubkey'])
            want = ('OPEN', e['capacity'], e['ctn_after'], st.f1['w1_node'])
            if got != want:
                raise HarnessError(f'Ф6: C{e["i"]}\'s channel is not the stand\'s: state/capacity/ctn {got[:3]}, '
                                   f'expected {want[:3]}')

    def f6_after_measure(self):
        """(V10) the start without the probe left W1 locked: no Ci saw it"""
        for e in self.stand.f6:
            if self.stand.c[e['i']].has_peer(self.stand.f1['w1_node']):
                raise HarnessError(f'Ф6: W1 reached C{e["i"]} while the app ran without the probe')

    def reboot(self) -> dict:
        """BR-553 D9: `adb reboot` inside a scenario, up to a device the app can be started on (ctx.boot is the caller's, who
        may read Android before any start). B settled first; the scenario's logcat so far is judged with the pids the
        harness stopped until now, which are forgotten then: the numbers are used again; the Wi-Fi's route comes by itself
        (measured, README R3), reset only when it does not; B has noticed the dead connection — it would refuse
        the app's new one, and `ln_gate` would take the old one for live"""
        self.stand.b.settled()
        self.judge_logcat()
        self.dev.stopped_pids.clear()
        took = {'boot_s': self.dev.reboot()}
        t0 = time.time()
        while not wifi_route_ok(self.dev) and time.time() - t0 < 30:
            time.sleep(1)
        if not wifi_route_ok(self.dev) and not wifi_reset(self.dev):
            raise HarnessError('no route to 10.0.2.0/24 after the reboot (Wi-Fi reset tried)')
        took['b_noticed_s'] = self.stand.b.wait_gone(self.stand.f1['w1_node'])
        self.measure.setdefault('reboots', []).append(took)
        return took

    def ln_gate(self):
        """D4'(c): the app holds a live channel with B — W1 among B's peers and peer_state GOOD within 90 s"""
        return self.stand.b.wait_live(self.stand.f1['w1_node'])

    def password_field(self, its):
        """the dialog's text input: the first TextField under the OpenWalletDialog popup"""
        start = [i for i, it in enumerate(its) if it.get('name') == 'OpenWalletDialog' or
                 it.get('title') == 'Open Wallet']
        for i in range(start[0] if start else 0, len(its)):
            if 'TextField' in its[i].get('class', '') or 'TextInput' in its[i].get('class', ''):
                return i
        return None

    def type_password(self):
        """the digits through `adb input text` (inventory §2.5 rule 2), checked: the masked text must be as long as the
        password; otherwise the field is cleared and the digits typed again (each retry counted in the verdict)"""
        want = len(self.stand.password)
        for attempt in range(3):
            its = self.tree()
            f = self.password_field(its)
            if f is None:
                raise HarnessError('boot: no password field')
            self.tap_item(its[f])
            time.sleep(0.8)
            for _ in range(12):
                self.dev.keyevent('67')
            self.dev.input_text(self.stand.password)
            time.sleep(0.8)
            its = self.tree()
            f = self.password_field(its)
            n = len(its[f].get('displayText', '')) if f is not None else -1
            if n == want:
                if attempt:
                    self.measure.setdefault('password_retyped', 0)
                    self.measure['password_retyped'] += attempt
                return
            self.measure.setdefault('password_lengths_seen', []).append(n)
        raise HarnessError(f'boot: the password field never held {want} characters after `adb input text`')

    def ensure_home(self):
        try:
            if find(self.tree(), name='homePartOnchain'):
                return
        except HarnessError:
            pass
        self.boot()

    # --- the evidence on disk: every text through redaction (E5, review round 1 R3) ---
    def save_evidence(self, name, reply=None, screenshot=True):
        """on a failed check: the tree (redacted) and a screenshot — none of a secure window, none of a screen whose
        text needed redaction (a picture cannot be redacted); returns the evidence's relative name"""
        self.evidence_n += 1
        base = f'{self.evidence_n:02d}-{name}'
        if reply is None:
            try:
                reply = self.probe.tree()
            except HarnessError:
                reply = None
        clean = {}
        if reply is not None:
            clean = redact.redact_tree(reply, self.stand.seed_words, self.wordlist)
            with open(os.path.join(self.evidence, base + '.tree.json'), 'w', encoding='utf-8') as f:
                json.dump(clean, f, indent=1)
        if screenshot and not clean.get('secure') and not clean.get('redacted'):
            self.dev.screenshot(os.path.join(self.evidence, base + '.png'))
        return base

    def write_text(self, name, body, xml=False):
        """a text for the evidence (S4's uiautomator dumps, a traceback): redacted (a dump keeps its markup)"""
        seed = self.stand.seed_words
        clean = redact.redact_xml(body, seed, self.wordlist) if xml else redact.redact_lines(body, seed, self.wordlist)
        with open(os.path.join(self.evidence, name), 'w', encoding='utf-8') as f:
            f.write(clean)

    def write_verdict(self, v):
        """verdict.json and verdict.txt, every text of them redacted; returns the text (it is printed, and a caller's
        log is on disk too)"""
        clean = redact.redact_obj(v, self.stand.seed_words, self.wordlist)
        verdict.write(clean, self.evidence)
        return verdict.text(clean)

    # --- overlays (plan v1 P4) ---
    def overlay(self, fid):
        meta = self.faults[fid]
        with open(os.path.join(self.work, 'faults', fid, 'faulted'), 'rb') as f:
            self.dev.put(f'{APP_DIR}/{meta["target"]}', f.read())

    def revert(self, fid):
        meta = self.faults[fid]
        if meta['layer'] == 'qml':
            with open(os.path.join(self.work, 'faults', fid, 'original'), 'rb') as f:
                self.dev.put(f'{APP_DIR}/{meta["target"]}', f.read())
        else:
            self.dev.runas(f'rm -f {APP_DIR}/{meta["target"]}')

    def loaded(self, fids):
        metas = [self.faults[f] for f in fids]
        paths = [m['target'] for m in metas] + [m['target'] + 'c' for m in metas if m['layer'] == 'py']
        mods = [module_name(m['target']) for m in metas if m['layer'] == 'py']
        return self.probe.call('loaded', paths=paths, modules=mods)['result']

    def check_overlaid(self, fids):
        """liveness: the file the app loads is the fault's, and a Python fault was loaded from its source"""
        got = self.loaded(fids)
        for fid in fids:
            m = self.faults[fid]
            if got['files'].get(m['target']) != m['faulted_sha256']:
                raise HarnessError(f'fault {fid} not loaded: {m["target"]} on the device is not the overlay')
            if m['layer'] == 'py':
                mod = got['modules'].get(module_name(m['target'])) or {}
                if mod.get('loader') != 'SourceFileLoader' or not str(mod.get('origin')).endswith(m['target']):
                    raise HarnessError(f'fault {fid} not loaded: module loaded by {mod.get("loader")} from {mod.get("origin")}')
        return got

    def check_reverted(self, fids):
        got = self.loaded(fids)
        ok = True
        for fid in fids:
            m = self.faults[fid]
            if m['layer'] == 'qml':
                ok &= got['files'].get(m['target']) == m['packed_sha256']
            else:
                mod = got['modules'].get(module_name(m['target'])) or {}
                ok &= got['files'].get(m['target']) is None
                ok &= got['files'].get(m['target'] + 'c') == m['packed_pyc_sha256']
                ok &= mod.get('loader') == 'SourcelessFileLoader'
        return ok, got

    # --- one scenario ---
    def judge_logcat(self):
        """the detectors over the logcat since the last call of this scenario (its start, or a reboot)"""
        off, self.logcat_mark = self.logcat_mark, self.dev.logcat_offset()
        self.logcat_hits += detectors.scan_logcat(self.dev.logcat_since(off), self.allowlist(),
                                                  stopped_pids=self.dev.stopped_pids)

    def run_scenario(self, scen):
        """runs scen.run(ctx); returns {'checks': [...], 'detectors': [...]}. The app's logs are read of every process of the
        scenario (BR-553 D7): the files as they were at its start, and whatever was written beyond"""
        self.logcat_mark, self.logcat_hits = self.dev.logcat_offset(), []
        log_sizes = self.dev.app_log_sizes()
        self.dev.stopped_pids.clear()
        checks = []
        self.last_teardown = None
        try:
            checks = scen.run(self)
        finally:
            # BR-462 F5 (plan v2 D8): B settled FIRST, before the detectors and before anything may stop the app (the next
            # scenario's boot, prove's revert) — a payment in flight is never cut by a force-stop. Its failure is kept
            # beside the scenario's own outcome, never in its place
            if getattr(scen, 'SETTLES_B', False):
                self.last_teardown = self.settle_b()
            hits, expected = [], 0
            if getattr(scen, 'DETECTORS', True):
                self.judge_logcat()
                lines = self.dev.app_log_since(log_sizes)
                found = detectors.scan_applog(lines, self.allowlist())
                if self.options.get('expect_log'):       # D10: the lines this fault is bound to cause, counted
                    rest = detectors.scan_applog(lines, self.allowlist() + [re.compile(x) for x in self.options['expect_log']])
                    expected, found = len(found) - len(rest), rest
                hits = [{'kind': k, 'line': l} for k, l in self.logcat_hits + found]
        out = {'checks': checks, 'detectors': hits, 'teardown': self.last_teardown}
        if self.options.get('expect_log'):
            out['expected_log_lines'] = expected
        return out

    def settle_b(self):
        """B's channel read settled (peer.settled); None, or what kept it from settling"""
        try:
            self.stand.b.settled()
            return None
        except HarnessError as e:                       # OracleTimeout included (F4)
            return f'B did not settle after the scenario: {e}'


def check_status(result) -> str:
    named = [c for c in result['checks'] if not c.diagnostic]
    if result['detectors'] or any(not c.ok for c in named):
        return 'red'
    return 'green'


def scenario_entry(sid, scen, result, retried=None):
    entry = {'id': sid, 'title': scen.TITLE, 'status': check_status(result),
             'checks': [c.as_dict() for c in result['checks']], 'detectors': result['detectors']}
    if retried:
        entry['retried'] = True
        entry['first_messages'] = retried
    if result.get('teardown'):
        entry['teardown'] = result['teardown']
    return entry


def smoke(ctx, sids):
    out = []
    for sid in sids:
        scen = load_scenario(sid)
        t0 = time.time()
        try:
            res = ctx.run_scenario(scen)
        except HarnessError as e:
            # a harness failure is this scenario's (status error, exit 3), the others keep their results
            entry = {'id': sid, 'title': scen.TITLE, 'status': 'error', 'note': str(e), 'checks': [],
                     'detectors': [], 'evidence': ctx.save_evidence(f'{sid.lower()}-harness-error')}
            if ctx.last_teardown:
                entry['teardown'] = ctx.last_teardown
            entry['seconds'] = round(time.time() - t0)
            out.append(entry)
            continue
        failed = [c for c in res['checks'] if not c.diagnostic and not c.ok]
        if check_status(res) == 'red' and not res['detectors'] and all(c.kind == 'assert' for c in failed):
            # D4: one retry, for an assertion red only, written into the verdict; a detector hit, a missing element or
            # a timeout is never retried
            first = [c.message for c in failed]
            res = ctx.run_scenario(scen)
            out.append(scenario_entry(sid, scen, res, retried=first))
        else:
            out.append(scenario_entry(sid, scen, res))
        out[-1]['seconds'] = round(time.time() - t0)
    return out, []


FAULT_ONLY = 'fault-only.txt'   # BR-462 E11: written into the work dir by entry.sh for `prove ONLY=S<n>:<fault id>`


def chosen_faults(ctx, scen, sid) -> dict:
    """the named faults this prove runs: all of the scenario's, or the one entry.sh chose (a work-dir file)"""
    path = os.path.join(ctx.work, FAULT_ONLY)
    if not os.path.exists(path):
        return dict(scen.FAULTS)
    fid = open(path, encoding='utf-8').read().strip()
    if fid not in scen.FAULTS:
        raise HarnessError(f'prove {sid}: fault {fid!r} is not one of the scenario\'s ({sorted(scen.FAULTS)})')
    ctx.measure['fault_only'] = fid
    return {fid: scen.FAULTS[fid]}


def prove(ctx, sid):
    """baseline green, then per named fault: overlay → red on ITS check with an assertion → revert → sha → green"""
    scen = load_scenario(sid)
    faults = chosen_faults(ctx, scen, sid)
    scenarios = []
    proofs = []
    base = ctx.run_scenario(scen)
    scenarios.append(scenario_entry(sid, scen, base))
    if check_status(base) != 'green':
        scenarios[-1]['note'] = 'baseline red: nothing to prove'
        return scenarios, proofs
    for fid, check_id in faults.items():
        meta = ctx.faults[fid]
        proof = {'fault': fid, 'scenario': sid, 'check': check_id, 'layer': meta['layer']}
        product = meta['layer'] != 'harness'
        py = [meta['target']] if meta['layer'] == 'py' else []
        try:
            if product:
                ctx.overlay(fid)
                if getattr(scen, 'BOOTS', False):
                    ctx.options = {'overlaid': [fid]}
                else:
                    ctx.boot(py_targets=py)
                    proof['loaded'] = ctx.check_overlaid([fid])
                    ctx.options = {}
            else:
                ctx.options = dict(meta['harness'])
            if meta.get('expect_log'):
                ctx.options['expect_log'] = meta['expect_log']
            res = ctx.run_scenario(scen)
            if product and getattr(scen, 'BOOTS', False):
                proof['loaded'] = ctx.check_overlaid([fid])
            named = [c for c in res['checks'] if c.id == check_id]
            c = named[0] if named else None
            proof['red'] = {'status': 'missing' if c is None else ('green' if c.ok else 'red'),
                            'kind': None if c is None else c.kind, 'message': '' if c is None else c.message}
            proof['other_checks'] = [x.as_dict() for x in res['checks'] if x.id != check_id]
            proof['detectors'] = res['detectors']
            if 'expected_log_lines' in res:
                proof['expected_log_lines'] = res['expected_log_lines']
            if res.get('teardown'):
                proof['teardown'] = res['teardown']
        except HarnessError as e:
            proof['status'] = 'error'
            proof['error'] = str(e)
            proof.setdefault('red', {})
        finally:
            ctx.options = {}
            if product:
                ctx.revert(fid)
        try:
            if product:
                ctx.boot(py_targets=py)
                ok, got = ctx.check_reverted([fid])
                proof['reverted'] = {'sha_ok': ok, 'loaded': got}
            else:
                proof['reverted'] = {'sha_ok': True, 'note': 'a harness fault: nothing on the device'}
            again = ctx.run_scenario(scen)
            proof['green_after'] = check_status(again)
        except HarnessError as e:
            proof['status'] = 'error'
            proof['error'] = proof.get('error') or str(e)
            proof.setdefault('reverted', {'sha_ok': None})
            proof.setdefault('green_after', 'error')
        if 'status' not in proof:
            r = proof['red']
            if r['status'] == 'green':
                proof['status'] = 'survivor'
            elif r['status'] == 'red' and r['kind'] == 'assert' and (sid == 'S3' or not proof['detectors']) \
                    and proof['reverted']['sha_ok'] and proof['green_after'] == 'green':
                proof['status'] = 'proven'
            else:
                proof['status'] = 'not proven'
        proofs.append(proof)
    return scenarios, proofs


def no_proof_error(sid, scenarios, proofs):
    """BR-462 E11: a prove that proved nothing is never green (an empty fault filter, a red baseline): an error"""
    if proofs:
        return None
    return f'prove {sid} made no proof' + (' (baseline not green)' if scenarios and scenarios[0]['status'] != 'green'
                                           else '')


def run(args):
    ctx = Ctx(args)
    errors = []
    scenarios, proofs = [], []
    device = {}
    try:
        if not wifi_reset(ctx.dev):
            raise HarnessError('the emulator has no route to 10.0.2.0/24 (Wi-Fi reset tried)')
        ctx.f1_before_install()
        ctx.f6_before_install()
        ctx.install()
        ctx.measure_without_probe()
        ctx.f1_after_measure()
        ctx.f6_after_measure()
        ctx.provision()
        if args.target == 'smoke':
            scenarios, proofs = smoke(ctx, args.scenarios)
        else:
            scenarios, proofs = prove(ctx, args.scenarios[0])
            e = no_proof_error(args.scenarios[0], scenarios, proofs)
            if e:
                errors.append(e)
        ctx.measure_after()
        boot = os.path.join(ctx.work, 'boot.txt')
        if os.path.exists(boot):
            ctx.measure['V7_cold_boot'] = open(boot).read().strip()
        device = {'android': ctx.dev.shell('getprop ro.build.version.release').strip(),
                  'sdk': ctx.dev.shell('getprop ro.build.version.sdk').strip(),
                  'model': 'pixel_6 AVD', 'keyboard': 'hw.keyboard=no (Gboard)',
                  'checkjni': detectors.CHECKJNI in '\n'.join(ctx.dev.logcat_since(0))}
        if not device['checkjni']:
            errors.append('CheckJNI is off (no «Late-enabling -Xcheck:jni» in logcat): the run is invalid')
        if getattr(ctx, 'seed_hits', None):
            h = ctx.seed_hits
            ctx.measure['seed_words_on_screens'] = h['trees']
            errors.append(f'a word of the run\'s seed on {h["trees"]} screen(s), first at item {h["first"]["index"]} '
                          f'({h["first"]["class"]}): the stand\'s denylist misses a word the app shows')
        else:
            ctx.measure['seed_words_on_screens'] = 0
    except HarnessError as e:
        errors.append(str(e))
        ctx.save_evidence('harness-error')
    except Exception as e:
        errors.append(f'{type(e).__name__}: {e}')
        ctx.write_text('harness-traceback.txt', traceback.format_exc())
    result, code = verdict.overall(scenarios, proofs, errors)
    fault_ids = sorted(ctx.faults)
    v = {
        'format': verdict.FORMAT, 'target': args.target, 'run': args.run, 'ref': args.ref,
        'apk': {'path': args.apk, 'sha256': args.apk_sha256},
        'images': {'emulator': args.emu_image, 'stand': args.stand_image},
        'harness': {**verdict.harness_record(HERE, args.scenarios, fault_ids), 'commit': args.harness_commit},
        'device': device, 'measurements': ctx.measure, 'errors': errors,
        'scenarios': scenarios, 'proofs': proofs, 'result': result, 'exit': code,
    }
    if args.target == 'smoke':
        v['smoke'] = getattr(args, 'smoke', None)          # BR-553: which part of which run this session is (run.json, entry.sh)
    print(ctx.write_verdict(v))
    return code
