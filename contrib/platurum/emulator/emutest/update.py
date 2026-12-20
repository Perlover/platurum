"""S26 — the app updated over the previous release (BR-644, track emu-update): what the scenario needs of the device, the
stand and the two builds.

The previous release's test APK (the release REF updates, emu.py default_previous; `make … PREVIOUS=<ref>` overrides it) is
found or built by run.sh like REF's, checked against REF's (emu.py check-previous: the same package, the same debug key,
a versionCode not above REF's, the same probe, the same directory — the session mounts it as /apks) and named in the work dir's
run.json (`previous`). A run of S26: the app UNINSTALLED (its data gone with it: every run starts from a fresh install of
the previous release), the previous APK installed, a config without a wallet (Ф7's), the new-wallet wizard restores W2 —
a seed drawn by this module for the run, never the stand's W1: W1's channels live at B and at C1–C5, and a wallet
restored from its seed without them would meet them as unknown channels. Then everything the person does is done on that
build, the app is stopped, REF's APK installed OVER it (`adb install -r`: never an uninstall, never a clear), and REF opens
the same wallet file.

Expected values come from outside the app: the seed's addresses and on-chain coins from bitcoind (a descriptor of the
seed's account key, derived here with the standard library and checked once per session against the stand's W1, whose
addresses REF's own CLI wrote), the channel and the Lightning payments from B, the builds' versions from their build
records, the file of the place from the shell.
"""
import ast
import hashlib
import hmac
import os
import re
import secrets
import time
from decimal import Decimal

from . import away, br31, places, restore
from .device import PKG, HarnessError, find, subtree
from .peer import PR_PAID, Peer
from .stand import SAT, btc_to_sat, rpc, tx_fee_sat

APKS = '/apks'                       # session.sh mounts the directory of REF's APK here; the previous APK lies beside it
SEED_PREFIX_SEGWIT = '100'           # electrum/version.py SEED_PREFIX_SW: the seed type the wizard restores as «segwit»
SEED_WORDS = 12
TPRV = bytes.fromhex('04358394')     # BIP32's version bytes of a testnet private key («tprv»; regtest uses them too)
_B58 = '123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz'
VERSION_PYC = 'electrum/version.pyc'  # PLATURUM_VERSION lives in version.py: its packed bytes tell two releases apart
                                     # (between two releases another file does: emu.py code_marker, run.json previous.marker)


# --- the run's seed and its coins (bitcoind derives the addresses) ------------------------------------------------------
def load_words(path: str) -> list:
    with open(path, encoding='utf-8') as f:
        return [w.strip() for w in f if w.strip()]


def old_words(ref_root: str) -> frozenset:
    """the words of Electrum's OLD seed format (electrum/old_mnemonic.py `_words`, read as a literal, never imported): a
    seed made of them alone would be restored as an old seed"""
    with open(os.path.join(ref_root, 'electrum', 'old_mnemonic.py'), encoding='utf-8') as f:
        tree = ast.parse(f.read())
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and any(getattr(t, 'id', None) == '_words' for t in node.targets):
            return frozenset(ast.literal_eval(node.value))
    raise HarnessError('S26: no _words in electrum/old_mnemonic.py')


def seed_version(words) -> str:
    """the hex of Electrum's seed version of `words` (mnemonic.is_new_seed: HMAC-SHA512 keyed «Seed version» over the
    normalized text — lower-case ASCII words joined by one space are their own normal form)"""
    return hmac.new(b'Seed version', ' '.join(words).encode(), hashlib.sha512).hexdigest()


def draw_seed(wordlist, old, avoid=(), below=secrets.randbelow, bound=200_000):
    """twelve words of `wordlist` whose seed version starts with the segwit prefix, not all of them words of the old
    format (that would make an old seed), none in `avoid`; returns (words, draws). The prefix has 12 bits: about one
    draw in 4 096 passes"""
    avoid = set(avoid)
    pool = [w for w in wordlist if w not in avoid]
    for n in range(1, bound + 1):
        words = [pool[below(len(pool))] for _ in range(SEED_WORDS)]
        if seed_version(words).startswith(SEED_PREFIX_SEGWIT) and not all(w in old for w in words):
            return words, n
    raise HarnessError(f'S26: no segwit seed in {bound} draws')


def bip32_seed(words) -> bytes:
    """mnemonic.Mnemonic.mnemonic_to_seed with no passphrase"""
    return hashlib.pbkdf2_hmac('sha512', ' '.join(words).encode(), b'electrum', 2048)


def b58check(payload: bytes) -> str:
    data = payload + hashlib.sha256(hashlib.sha256(payload).digest()).digest()[:4]
    n = int.from_bytes(data, 'big')
    out = ''
    while n:
        n, r = divmod(n, 58)
        out = _B58[r] + out
    return '1' * (len(data) - len(data.lstrip(b'\0'))) + out


def master_xprv(seed: bytes, version: bytes = TPRV) -> str:
    """BIP32's master private key of `seed`, serialized (depth 0, no parent, child 0)"""
    i = hmac.new(b'Bitcoin seed', seed, hashlib.sha512).digest()
    return b58check(version + b'\0' + b'\0' * 4 + b'\0' * 4 + i[32:] + b'\0' + i[:32])


def descriptors(words) -> tuple:
    """the receiving and change descriptors of a segwit Electrum seed: its account is m/0h, p2wpkh
    (keystore.from_seed: «m/0h/» for a segwit seed)"""
    x = master_xprv(bip32_seed(words))
    return f'wpkh({x}/0h/0/*)', f'wpkh({x}/0h/1/*)'


def public(desc: str, rpc=rpc) -> str:
    """the descriptor with the checksum bitcoind computes for it. Its public form cannot serve: a tpub cannot take the
    hardened step 0h (measured 17.12 on the stand: deriveaddresses «Cannot derive script without private keys»), so the
    private key of the run's throwaway regtest seed goes to bitcoind (never to a log or the evidence)"""
    return f'{desc}#{rpc("getdescriptorinfo", desc)["checksum"]}'


def address(words, index: int = 0, rpc=rpc) -> str:
    return rpc('deriveaddresses', public(descriptors(words)[0], rpc=rpc), [index, index])[0]


def onchain_sat(words, rpc=rpc, gap=60) -> int:
    """the seed's confirmed coins as bitcoind's UTXO set holds them (receiving and change, `gap` addresses each)"""
    descs = [{'desc': public(d, rpc=rpc), 'range': gap} for d in descriptors(words)]
    return btc_to_sat(rpc('scantxoutset', 'start', descs)['total_amount'])


def check_derivation(ctx):
    """once per session: W1's first receiving address, derived here from the stand's seed, is the one REF's CLI wrote
    (stand/w1-addresses.json) — else a harness error (the seed's coins would be read at addresses that are not its own)"""
    m = ctx.measure.setdefault('S26', {})
    if m.get('derivation_checked'):
        return
    got = address(list(ctx.stand.seed_words), 0)
    if got != ctx.stand.addresses[0]:
        raise HarnessError('S26: the derivation of a seed\'s addresses does not give W1\'s first address (the stand\'s)')
    m['derivation_checked'] = True


# --- the device: the package as Android reads it ------------------------------------------------------------------------
def package_info(dump: str) -> dict:
    """`dumpsys package <pkg>`: versionName, versionCode, firstInstallTime, lastUpdateTime of the installed package (the
    first «Packages:» block); {} when the package is not installed"""
    at = dump.find(f'Package [{PKG}]')
    if at < 0:
        return {}
    block = dump[at:]
    out = {}
    for key in ('versionName', 'versionCode', 'firstInstallTime', 'lastUpdateTime'):
        m = re.search(rf'\b{key}=([^\s]+(?: [0-9:]+)?)', block)
        out[key] = m.group(1) if m else None
    if out.get('versionCode'):
        out['versionCode'] = int(re.match(r'\d+', out['versionCode']).group(0))
    return out


def installed(ctx) -> dict:
    return package_info(ctx.dev.shell(f'dumpsys package {PKG}', check=False))


def device_sha(ctx, rel: str):
    out = ctx.dev.runas(f'sha256sum {rel} 2>/dev/null', check=False).split()
    return out[0].decode(errors='replace') if out and len(out[0]) == 64 else None


def adb_install(ctx, apk: str, update: bool):
    """`adb install` (a fresh one, or `-r` over the installed package), its answer «Success» or a harness error"""
    args = ('install', '-r', apk) if update else ('install', apk)
    out = ctx.dev.adb(*args, timeout=300, check=False).decode(errors='replace')
    if 'Success' not in out:
        raise HarnessError(f'adb {" ".join(args[:-1])} {os.path.basename(apk)}: {out.strip()[-300:]!r}')


def uninstall(ctx):
    """every process of the app stopped (registered as the harness's), the logs it wrote judged (they go with the app),
    the package uninstalled, the place files of Download removed (they were that app's)"""
    if installed(ctx):
        ctx.dev.stop_all()
        ctx.judge_applog()
        out = ctx.dev.adb('uninstall', PKG, timeout=120, check=False).decode(errors='replace')
        if 'Success' not in out:
            raise HarnessError(f'adb uninstall: {out.strip()[-200:]!r}')
    ctx.cleared = True
    ctx.unlocked = False
    ctx.log_sizes = {}
    ctx.dev.shell(f'rm -f {places.DOWNLOAD}/*', check=False)


def marker(prev: dict) -> str:
    """the packed file that tells the previous release's code from REF's (emu.py check-previous; a run.json of before
    expansion 2 of track s26-prev names none: version.pyc)"""
    return prev.get('marker') or VERSION_PYC


def install_previous(ctx, prev: dict) -> dict:
    """the previous release installed fresh, its config without a wallet (Ф7's), started up to the wizard's first page;
    the premise that it IS the previous release: Android's versionName is its build record's and the code the app
    runs is its APK's (the packed file emu.py check-previous chose to tell the two builds apart, run.json `previous.marker`:
    version.pyc, or between two releases another file of the code) — else a harness error (S26 must never pass on REF
    alone)"""
    uninstall(ctx)
    adb_install(ctx, f'{APKS}/{prev["apk"]}', update=False)
    ctx.dev.shell(f'pm grant {PKG} android.permission.POST_NOTIFICATIONS', check=False)
    ctx.provision_config()
    first = restore.start_new_phone(ctx)
    info = installed(ctx)
    mark = marker(prev)
    sha = device_sha(ctx, f'files/app/{mark}')
    if info.get('versionName') != prev['version_name'] or sha != prev['version_pyc']:
        raise HarnessError(f'S26: the installed app is not the previous release: versionName {info.get("versionName")!r} '
                           f'(its record: {prev["version_name"]!r}), {mark} {"its APK" if sha == prev["version_pyc"] else "another"}')
    if first != 'WCWalletName':
        raise HarnessError(f'S26: the previous release did not open the new-wallet wizard on its name page ({first})')
    return info


def update(ctx, ref_apk: str, fresh=False) -> dict:
    """REF's APK over the installed previous release: every process stopped and its logs judged, `adb install -r`. The
    harness fault s26-fresh-install (fresh=True) uninstalls first and installs REF fresh — what an update must never be"""
    before = installed(ctx)
    ctx.dev.stop_all()
    ctx.judge_applog()
    if fresh:
        ctx.dev.adb('uninstall', PKG, timeout=120, check=False)
        ctx.log_sizes = {}
        adb_install(ctx, ref_apk, update=False)
        ctx.dev.shell(f'pm grant {PKG} android.permission.POST_NOTIFICATIONS', check=False)
        ctx.provision_config()
    else:
        adb_install(ctx, ref_apk, update=True)
    return {'before': before, 'after': installed(ctx)}


# --- the first start of the updated app and the unlock ----------------------------------------------------------------
def first_screen(its):
    """what the app shows at start: 'dialog' (Open Wallet), 'list' (the wallet list), or the wizard's page; None yet"""
    if find(its, name='OpenWalletDialog') or find(its, text='Open Wallet'):
        return 'dialog'
    page = restore.wizard_page(its)
    if page:
        return page
    if find(its, text='Not loaded'):
        return 'list'
    return None


def start_updated(ctx) -> str:
    """the first start after the update (p4a unpacks the new code on it — an overlay written before would be overwritten),
    up to its first screen; a fault `prove` runs is overlaid then and the app started again (S26 is BOOTS)"""
    ctx.start_app()
    first = ctx.wait_for(first_screen, 90)
    faults = (ctx.options or {}).get('overlaid') or []
    if faults:
        py = [ctx.faults[f]['target'] for f in faults if ctx.faults[f]['layer'] == 'py']
        ctx.dev.stop_all()
        for f in faults:
            ctx.overlay(f)
        ctx.start_app(py_targets=py)
        first = ctx.wait_for(first_screen, 90)
    if not first:
        raise HarnessError('S26: the updated app showed neither «Open Wallet», the wallet list nor the wizard in 90 s')
    return first


def screen(its) -> dict:
    """what is on screen, for a red's message: the wizard's page, the popups, the longer texts"""
    return {'page': restore.wizard_page(its), 'popups': away.open_popups(its),
            'texts': [t for t in away.texts(its) if len(t) > 12][:8]}


def open_wallet(ctx, first: str) -> dict:
    """the person opens the wallet with its password: {'outcome': 'home'} or what stood in its way — the wizard instead of
    the dialog, or no Home 90 s after Unlock (a red, not a harness error: the wallet did not open)"""
    if first not in ('dialog', 'list'):
        return {'outcome': 'wizard', **screen(ctx.tree())}
    for attempt in range(2):
        try:
            ctx._unlock(None)
            return {'outcome': 'home'}
        except Exception as e:                    # DialogGone once (BR-564), a Home that never came
            if type(e).__name__ == 'DialogGone' and not attempt:
                ctx.measure['open_wallet_reopened'] = ctx.measure.get('open_wallet_reopened', 0) + 1
                continue
            if isinstance(e, HarnessError) and 'did not appear' in str(e):
                return {'outcome': 'no home', **screen(ctx.tree())}
            raise
    raise HarnessError('S26: the «Open Wallet» dialog closed twice before the password')


# --- what the person sees -----------------------------------------------------------------------------------------------
_FORMAT_CHARS = re.compile('[\u200e\u200f\u202a-\u202e\u2066-\u2069]')


def norm(texts) -> list:
    """the texts as a person reads them: spaces of every kind one space (BR-31's normalize), bidi marks gone, the minus
    sign U+2212 as «-»"""
    return [br31.normalize(_FORMAT_CHARS.sub('', t).replace('\u2212', '-')) for t in texts if t]


def stable(ctx, read, bound=30.0, gap=1.5):
    """read(ctx) until two reads `gap` apart agree and are not empty (≤ bound); the last read"""
    prev, t0 = None, time.time()
    while True:
        got = read(ctx)
        if got and got == prev:
            return got
        if time.time() - t0 > bound:
            return got
        prev = got
        time.sleep(gap)


_SIGNED = re.compile(r'^[+-][0-9][0-9 ]*$')


def history_amounts(its) -> list:
    """the signed amounts of the History list's rows (M3HistoryDelegate), top first"""
    out = []
    for i in find(its, cls='M3HistoryDelegate'):
        ts = [t for t in norm(x.get('text') for x in subtree(its, i)) if _SIGNED.match(t)]
        out.append(ts[0] if ts else '')
    return out


def read_history(ctx) -> list:
    places.nav(ctx, 'History')
    return stable(ctx, lambda ctx: history_amounts(ctx.tree()))


def channel_rows(its) -> list:
    """the rows of the Channels tab (M3ChannelDelegate): every text of each row"""
    return [norm(x.get('text') for x in subtree(its, i)) for i in find(its, cls='M3ChannelDelegate')]


def read_channels(ctx) -> list:
    places.nav(ctx, 'Channels')
    return stable(ctx, lambda ctx: channel_rows(ctx.tree()))


def request_rows(its) -> list:
    """the rows of «Pending payment requests» (M3InvoiceDelegate): every text of each row"""
    return [norm(x.get('text') for x in subtree(its, i)) for i in find(its, cls='M3InvoiceDelegate')]


def read_requests(ctx) -> list:
    """Home → press and hold «Receive» (the page of the payment requests) → its rows → Back to Home"""
    ctx.ensure_home()
    places.nav(ctx, 'Wallet')
    its = ctx.tree()
    r = find(its, name='homeReceive')
    if not r:
        raise HarnessError('S26: no homeReceive on Home')
    x, y = ctx.mapper.physical(*_center(its[r[0]]))
    ctx.dev.shell(f'input swipe {int(x)} {int(y)} {int(x)} {int(y)} 1500')
    if not ctx.wait_for(lambda its: find(its, name='ReceiveRequests') or None, 15):
        raise HarnessError('S26: the page of the payment requests did not open on a press and hold of «Receive»')
    rows = stable(ctx, lambda ctx: request_rows(ctx.tree()), bound=15)
    away.back_home(ctx)
    return rows


def _center(it):
    x, y, w, h = it['rect']
    return x + w / 2, y + h / 2


def onchain_texts(ctx) -> list:
    its = ctx.tree()
    idx = find(its, name='homePartOnchain')
    return norm(x.get('text') for x in subtree(its, idx[0])) if idx else []


def wait_onchain(ctx, want: str, bound=60.0) -> list:
    """Home's on-chain part until it shows `want` (≤ bound); its texts"""
    ctx.ensure_home()
    places.nav(ctx, 'Wallet')
    t0, got = time.time(), []
    while time.time() - t0 < bound:
        got = onchain_texts(ctx)
        if want in got:
            break
        time.sleep(1.5)
    return got


def read_place(ctx) -> dict:
    """Settings → Channel backup: the places' rows (their texts, whether ticked); the page left"""
    places.open_page(ctx)
    its = ctx.tree()
    rows = []
    for i in find(its, name='channelBackupPagePlace'):
        rows.append({'checked': bool(its[i].get('checked')), 'texts': norm(x.get('text') for x in subtree(its, i))})
    places.leave_page(ctx)
    return {'rows': rows}


def file_sha(ctx, name: str):
    return places.downloads(ctx).get(name)


def settled_sha(ctx, name: str, quiet=6.0, bound=60.0):
    """the place file's sha256 once it has not changed for `quiet` s (a round in progress is waited out)"""
    t0, last, since = time.time(), file_sha(ctx, name), time.time()
    while time.time() - t0 < bound:
        time.sleep(1.5)
        now = file_sha(ctx, name)
        if now != last:
            last, since = now, time.time()
        elif time.time() - since >= quiet:
            break
    return last


def wait_rewritten(ctx, name: str, before, bound=60.0):
    """the place file's sha256 once it differs from `before` (≤ bound), else the same"""
    t0, now = time.time(), before
    while time.time() - t0 < bound:
        now = file_sha(ctx, name)
        if now not in (None, before):
            break
        time.sleep(2)
    return now


# --- the money: on-chain, the channel, the payments ---------------------------------------------------------------------
def btc(sat: int) -> str:
    return str((Decimal(sat) / SAT).quantize(Decimal('0.00000001')))


def fund(ctx, words, sat: int) -> str:
    """bitcoind's miner pays the seed's first receiving address `sat`, one block; Home shows it (≤ 90 s, else a harness
    error); returns the txid"""
    if rpc('getrawmempool'):
        restore.mine(1)
    txid = rpc('sendtoaddress', address(words, 0), btc(sat), wallet='miner')
    restore.mine(1)
    want = br31.format_sat(sat)
    got = wait_onchain(ctx, want, bound=90)
    if want not in got:
        raise HarnessError(f'S26: Home does not show the {want} sat the stand paid the wallet ({got})')
    return txid


def b_peer(st, point: str) -> Peer:
    r = st.f1['b_rpc']
    return Peer(r['port'], r['user'], r['password'], point=point)


FIRST_CHANNEL = 'Do you want to create your first channel?'   # ChannelsTab.qml openChannel(): a wallet without channels


def first_channel_window(ctx):
    """Channels → Open Channel; a wallet with no channel is asked first (the channel backup's text and «Do you want to
    create your first channel?», Yes/No — never met by W1, which always holds channels): «Yes»; the URI field shown"""
    places.leave_page(ctx)
    places.nav(ctx, 'Channels')
    places.tap_button(ctx, 'Open Channel')
    got = ctx.wait_for(lambda its: (['uri'] if places.uri_field(its) is not None else None)
                       or (['ask'] if any(FIRST_CHANNEL in (it.get('text') or '') for it in its) else None), 15)
    if got == ['ask']:
        places.tap_button(ctx, 'Yes')
        ctx.measure.setdefault('S26', {})['first_channel_asked'] = True
        got = ctx.wait_for(lambda its: places.uri_field(its) is not None or None, 15) and ['uri']
    if got != ['uri']:
        raise HarnessError('S26: the Open Channel dialog has no URI field')


def open_channel(ctx, sat: int) -> dict:
    """the app opens a channel of `sat` to B through its own window (S11's steps; the place chosen before), «Success!»;
    B lists exactly one new channel, mined until B calls it OPEN and the app's node is B's live peer. Returns {'peer' (B,
    read at that channel), 'point', 'node' (the app's node id as B reports it), 'fee' (of the funding, by bitcoind)}"""
    st = ctx.stand
    known = {c['channel_point'] for c in st.b.call('list_channels')}
    first_channel_window(ctx)
    places.type_connect(ctx, places.connect_string(st))
    places.connect(ctx)
    places.type_amount(ctx, sat)
    places.to_confirm(ctx)
    places.tap_button(ctx, 'Yes')
    if not ctx.wait_for(lambda its: find(its, text='Success!'), 90):
        raise HarnessError(f'S26: the opening to B showed no «Success!» '
                           f'({[t for t in away.texts(ctx.tree()) if len(t) > 12][-4:]})')
    places.tap_button(ctx, 'Ok')
    places.leave_page(ctx)
    away.dismiss_close_app(ctx)
    new, t0 = [], time.time()
    while time.time() - t0 < 30 and len(new) != 1:
        new = [c for c in st.b.call('list_channels') if c['channel_point'] not in known]
        time.sleep(1)
    if len(new) != 1:
        raise HarnessError(f'S26: B lists {len(new)} new channels after the opening')
    point, node = new[0]['channel_point'], new[0]['remote_pubkey']
    peer = b_peer(st, point)
    t0, mined = time.time(), 0
    while peer.channel().get('state') != 'OPEN':
        if time.time() - t0 > 120:
            raise HarnessError(f'S26: B\'s channel is {peer.channel().get("state")} after {mined} blocks')
        restore.mine(1)
        mined += 1
        time.sleep(3)
    peer.wait_live(node)
    return {'peer': peer, 'point': point, 'node': node, 'fee': tx_fee_sat(point.split(':')[0]), 'mined': mined}


def pay_enabled(its):
    return [i for i in find(its, text='Pay...') if its[i].get('enabled', True)]


def app_pays(ctx, peer: Peer, sat: int, memo: str) -> dict:
    """B's request of `sat` by a `lightning:` intent, the page's «Pay...» pressed once its place is still, a confirmation
    if any; B's status and B's side read settled. {'status', 'before', 'after'}"""
    before = peer.balance_sat()
    req = peer.add_request(btc(sat), memo=memo)
    ctx.dev.shell(f"am start -a android.intent.action.VIEW -d 'lightning:{req['lightning_invoice']}' {PKG}")
    if not ctx.wait_for(lambda its: pay_enabled(its) or None, 30):
        if not ctx.wait_for(lambda its: find(its, text='Pay...') or None, 5):
            raise HarnessError('S26: no invoice page with «Pay...» after the intent')
        away.back_home(ctx)                       # the page says the app cannot pay it: an outcome, not the harness's
        return {'status': None, 'before': before, 'after': peer.balance_sat(), 'note': '«Pay...» never enabled'}
    rect = None
    for _ in range(20):
        its = ctx.tree()
        idx = pay_enabled(its)
        if idx and its[idx[-1]]['rect'] == rect:
            break
        rect = its[idx[-1]]['rect'] if idx else None
        time.sleep(0.5)
    ctx.tap_item(its[pay_enabled(its)[-1]])
    time.sleep(1.5)
    for label in ('Pay', 'Yes', 'OK'):
        its = ctx.tree()
        if away.CLOSE_APP in away.open_popups(its):
            break
        idx = [i for i in find(its, text=label) if its[i].get('enabled', True)]
        if idx:
            ctx.tap_item(its[idx[-1]])
            break
    status, t0 = None, time.time()
    while time.time() - t0 < 30:
        status = peer.request(req['request_id'])['status']
        if status == PR_PAID:
            break
        time.sleep(1)
    after = peer.balance_sat()
    away.back_home(ctx)
    return {'status': status, 'before': before, 'after': after}


def b_pays(ctx, peer: Peer, sat: int) -> dict:
    """the app makes a Lightning request of `sat` (Receive → Create Invoice → Lightning), B pays it; B's side read
    settled before and after"""
    before = peer.balance_sat()
    bolt11 = away.create_ln_request(ctx, sat)
    away.back_home(ctx)
    r = peer.lnpay(bolt11, timeout=60)
    if not r.get('success'):
        raise HarnessError(f'S26: B could not pay the app\'s request of {sat} sat: {r.get("log", [])[-1:]}')
    return {'before': before, 'after': peer.balance_sat()}


# --- the judges (pure: the cells read them) ------------------------------------------------------------------------------
def judge_opens(pkg: dict, prev: dict, opened: dict):
    """after `adb install -r` the package is REF's build over the previous one — the same first install time, a later
    update time, REF's versionName — and the wallet opened with its password to Home"""
    b, a = pkg['before'], pkg['after']
    bad = []
    if b.get('versionName') != prev['version_name']:
        bad.append(f'before the update versionName {b.get("versionName")!r}, expected {prev["version_name"]!r}')
    if a.get('versionName') != prev['ref_version_name']:
        bad.append(f'after it versionName {a.get("versionName")!r}, expected REF\'s {prev["ref_version_name"]!r}')
    if not b.get('firstInstallTime') or a.get('firstInstallTime') != b.get('firstInstallTime'):
        bad.append(f'the first install time {b.get("firstInstallTime")} → {a.get("firstInstallTime")} (an update keeps it)')
    if opened.get('outcome') != 'home':
        bad.append(f'the wallet did not open to Home: {opened}')
    return not bad, '; '.join(bad)


def judge_history(before: list, after: list, want: list):
    """the History's signed amounts after the update are the hand-computed ones (as a multiset: rows of one second may
    swap) — and so they were before it"""
    ok = sorted(after) == sorted(want)
    return ok, '' if ok else (f'expected the History rows {want} (by hand from the scenario\'s steps); after the update '
                              f'{after}, before it {before}')


def judge_channel(rows: list, cap: str, paid: dict, sat: int):
    """one channel listed, «Open», capacity `cap`; the payment over it after the update: B's request «Paid», B's side
    +`sat`"""
    one = len(rows) == 1 and 'Open' in rows[0] and cap in rows[0]
    if not one:
        return False, f'expected one channel row «Open» with the capacity «{cap}»; got {rows}'
    if paid is None:
        return False, 'the channel row is right, the payment after the update was not made'
    ok = paid['status'] == PR_PAID and paid['after'] - paid['before'] == sat
    return ok, '' if ok else (f'the payment of {sat} sat after the update: B\'s request status {paid["status"]} '
                              f'(Paid is {PR_PAID}), B\'s side {paid["before"]} → {paid["after"]}')


def amount_in(row, sat: int) -> bool:
    return br31.format_sat(sat) in row


EXPIRES_IN = 'Expires in '   # invoices.get_status_str of an unpaid request with an expiry: «Expires» + util.age's «in about …»


def judge_request(before: list, after: list, sat: int):
    """the saved request of `sat` is listed after the update, still waiting to be paid — its row says «Expires in …»
    (the page lists every request that is not paid, an expired one too: «Expired») — and the list is the one of before"""
    has = [r for r in after if amount_in(r, sat)]
    ok = len(has) == 1 and any(t.startswith(EXPIRES_IN) for t in has[0]) and len(after) == len(before)
    return ok, '' if ok else (f'expected the saved request of {br31.format_sat(sat)} sat listed once, «{EXPIRES_IN}…», '
                              f'and the list as before ({len(before)} rows: {before}); after the update {len(after)} rows: '
                              f'{after}')


def judge_balance(texts: list, want: str):
    ok = want in texts
    return ok, '' if ok else f'expected Home\'s on-chain «{want}» (by hand); Home shows {texts}'


def place_key(rows: list) -> list:
    """what a place's row says of the place itself: ticked, its first line (the file's name), and its second line without
    the write status the row ends it with. The second line is «<where> · <status>» (ChannelBackupPage.qml's `supporting`,
    the same in v1.3.1): <where> is the person's answer whether another app copies the file («Phone memory · copied by
    Syncthing or another app» or «Phone memory only: …», qechannelbackup._row_of); <status> changes with any write or
    check between two reads (measured: «written 2026-12-17 18:03», prove fa57c8f18-20261217-181516; «will be written when
    the first channel opens», prove fa57c8f18-20261217-174521; and by qechannelbackup.place_status_text «Checking the
    file…» for a place not yet read back in this process) — the file's rewrite is judged by its sha256"""
    return [(r['checked'], r['texts'][:1], [t.rpartition(' · ')[0] for t in r['texts'][1:2]]) for r in rows]


def judge_backup(before: dict, after: dict, name: str, sha_before, sha_after):
    """the place is still set — one row, ticked, naming the file `name`, the person's answer on its copying kept, as
    before the update — and its file was written after the payment"""
    bad = []
    key = place_key(after['rows'])
    if len(key) != 1 or not key[0][0] or name not in ''.join(key[0][1]) or key != place_key(before['rows']):
        bad.append(f'the place\'s rows {after["rows"]} after the update, {before["rows"]} before')
    if sha_after in (None, sha_before):
        bad.append(f'the place file {name} was not written after the payment '
                   f'({"gone" if sha_after is None else "unchanged"})')
    return not bad, '; '.join(bad)
