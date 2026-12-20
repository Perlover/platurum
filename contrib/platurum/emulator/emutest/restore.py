"""Ф7 — the new phone inside a session (track emu-restore, BR-563/564 neighbours; plan v3 + v2 + edits G1, G2).

The old phone is the emulator as the stand left it: W1 open, its place file written. Once per session, lazily, in the
first Ф7 scenario and before any `pm clear` (old_phone), two copies of that file are kept out of the app's reach in the
shell's /data/local/tmp: copy A (every channel's state as the stand left it) and copy B (after each Ci paid the app a
request: Ci's record one state further). The new phone (new_phone): every process of the app stopped (pids registered),
the logs it wrote so far judged, `pm clear`, the notifications permission granted again, a config without any wallet,
a start that unpacks the app and stops at the wizard's first page, a fault overlaid again when `prove` runs one, then the
new-wallet wizard restores W1 from its seed (name w1, password 135791: ctx.boot works afterwards). The stand's W1 file is
never put again (`provision` refuses after the clear), and after the clear only a scenario marked F7 may run.

The seed is typed on the app's own keyboard (M3SeedKeyboard; the field is read-only on Android, no IME), letter keys by the
label of their key, each word closed by its suggestion chip; its words are allowed on screen only inside the declared
seed entry window (seed_window), inside the WCHaveSeed page, while the window is secure — by the probe's flag AND by
Android's window flag (`dumpsys window`, check_flag_secure). The harness never logs a word of the seed.

Everything reads the probe's tree through ctx.tree() (the seed guard counts there).
"""
import contextlib
import re
import time

from . import places, safety
from .device import PKG, HarnessError, center, find, subtree
from .stand import rpc

COPIES = '/data/local/tmp/pemu-f7'
NAMES = {'a': 'pemuf7a.txt', 'b': 'pemuf7b.txt'}      # no BIP39 word in either (the app shows the name)
REQUEST_SAT = 1000                                      # each Ci pays the app this much between copy A and copy B
WRITE_S = 90
WIZARD_SETTLE_S = 0.6                                   # Wizard.qml settleTimer: a tap within 300 ms of a page change is lost
RESTORE_PAGE = 'channelBackupRestorePage'
LATER = 'channelBackupRestoreLater'


# --- the old phone: two copies of the place file -------------------------------------------------------------------
def channel_ids(st) -> dict:
    """{channel id: the stand's peer} of every channel W1 holds: B's and each Ci's"""
    out = {st.f1['channel_id']: st.b}
    for e in st.f6:
        out[e['channel_id']] = st.c[e['i']]
    return out


def judge_copy(answer: dict, want: dict):
    """a place file's decoder answer against the peers' settled reads: want = {channel id: remote_ctn}. Every channel in
    the file, each with exactly one record, clean, at that ctn; returns the list of what is wrong"""
    bad = []
    if answer.get('kind') != 'keyed':
        return [f'the file is {answer.get("kind")}, not keyed by the seed']
    if sorted(answer.get('ids') or []) != sorted(want):
        bad.append(f'channels {sorted(answer.get("ids") or [])}, expected {sorted(want)}')
    for cid, ctn in sorted(want.items()):
        recs = [(s['ctn'], s['kind']) for s in answer.get('states') or [] if s['id'] == cid]
        if recs != [(ctn, 'clean')]:
            bad.append(f'{cid[:16]}: records {recs}, expected [({ctn}, clean)]')
    return bad


def wait_copy(ctx, name, want) -> dict:
    """the place file read by the decoder until it holds `want` (judge_copy), ≤ WRITE_S; else a harness error"""
    t0, bad, ans = time.time(), ['not read'], {}
    while time.time() - t0 < WRITE_S:
        ans = places.read_backup(ctx, name)
        bad = judge_copy(ans, want)
        if not bad:
            return ans
        time.sleep(2)
    raise HarnessError(f'Ф7 old phone: the place file never held the peers\' states: {"; ".join(bad)[:400]}')


def keep(ctx, src: str, key: str) -> str:
    dst = f'{COPIES}/{NAMES[key]}'
    ctx.dev.shell(f"mkdir -p {COPIES} && cp '{places.DOWNLOAD}/{src}' {dst}", check=False)
    got = ctx.dev.shell(f'sha256sum {dst}', check=False).split()
    if not got or len(got[0]) != 64:
        raise HarnessError(f'Ф7 old phone: copy {key} not kept ({got[:1]})')
    return got[0]


def old_phone(ctx):
    """once per session, before any `pm clear` (plan v2 Р1 п. 0, E8): copies A and B of W1's place file"""
    if getattr(ctx, 'f7', None):
        return ctx.f7
    if getattr(ctx, 'cleared', False):
        raise HarnessError('Ф7: the app was cleared before the old phone\'s copies were kept')
    st = ctx.stand
    ctx.ensure_home()
    files = places.ensure_place(ctx)
    name = places.place_files(ctx)
    if len(name) != 1:
        raise HarnessError(f'Ф7 old phone: {len(name)} place files in Download ({files})')
    name = name[0]
    peers = channel_ids(st)
    want = {cid: p.settled()['remote_ctn'] for cid, p in peers.items()}
    a = wait_copy(ctx, name, want)
    sha_a = keep(ctx, name, 'a')
    from . import away
    for e in st.f6:
        bolt11 = away.create_ln_request(ctx, REQUEST_SAT)
        away.back_home(ctx)
        r = st.c[e['i']].lnpay(bolt11, timeout=60)
        if not r.get('success'):
            raise HarnessError(f'Ф7 old phone: C{e["i"]} could not pay the app\'s request: {r.get("log", [])[-1:]}')
    want_b = {cid: p.settled()['remote_ctn'] for cid, p in peers.items()}
    moved = [cid for cid in want if st.f1['channel_id'] != cid and want_b[cid] <= want[cid]]
    if moved:
        raise HarnessError(f'Ф7 old phone: Ci\'s ctn did not move by its payment: {moved}')
    b = wait_copy(ctx, name, want_b)
    sha_b = keep(ctx, name, 'b')
    ctx.f7 = {'a': {'sha256': sha_a, 'answer': a}, 'b': {'sha256': sha_b, 'answer': b}, 'ctns_a': want,
              'ctns_b': want_b}
    ctx.measure['f7_old_phone'] = {'ctns_a': {k[:16]: v for k, v in want.items()},
                                   'ctns_b': {k[:16]: v for k, v in want_b.items()}}
    return ctx.f7


def put_copies(ctx, keys) -> list:
    """Download emptied, then the copies `keys` put there (cp from COPIES), each sha checked against ctx.f7"""
    ctx.dev.shell(f'rm -f {places.DOWNLOAD}/*', check=False)
    names = []
    for k in keys:
        ctx.dev.shell(f'cp {COPIES}/{NAMES[k]} {places.DOWNLOAD}/{NAMES[k]}', check=False)
        if places.downloads(ctx).get(NAMES[k]) != ctx.f7[k]['sha256']:
            raise HarnessError(f'Ф7: copy {k} in Download is not the kept one')
        names.append(NAMES[k])
    return names


# --- the new phone ----------------------------------------------------------------------------------------------------
def new_phone(ctx):
    """plan v2 Р1 п. 1–8: stop → logs judged → `pm clear` → permission → config → unpack → fault again → the wizard"""
    old_phone(ctx)
    ctx.dev.stop_all()
    ctx.judge_applog()
    ctx.dev.clear_data()
    ctx.cleared = True
    ctx.log_sizes = {}
    before = ctx.dev.shell(f'dumpsys package {PKG}', check=False)
    m = re.search(r'android\.permission\.POST_NOTIFICATIONS: granted=(\w+)', before)
    ctx.measure.setdefault('f7_notifications_after_clear', []).append(m.group(1) if m else None)
    ctx.dev.shell(f'pm grant {PKG} android.permission.POST_NOTIFICATIONS', check=False)
    ctx.provision_config()
    first = start_new_phone(ctx)
    if first != 'WCWalletName':
        raise HarnessError(f'Ф7: the new phone did not open the new-wallet wizard on its name page ({first})')
    faults = (ctx.options or {}).get('overlaid') or []
    if faults:
        py = [ctx.faults[f]['target'] for f in faults if ctx.faults[f]['layer'] == 'py']
        ctx.dev.stop_all()
        for f in faults:
            ctx.overlay(f)
        ctx.start_app(py_targets=py)
        if ctx.wait_for(lambda its: wizard_page(its) or None, 90) != 'WCWalletName':
            raise HarnessError('Ф7: no wizard after the fault was overlaid again')
    restore_wizard(ctx)


def start_new_phone(ctx):
    """the first start after the clear, up to the wizard's first page. Measured 13.12 (smoke 8d24bf912-20261213-040651):
    `pm clear` removes the app's task asynchronously, and a start right after it was killed («remove task», 0.1 s); such
    a process is the clear's (registered as the harness's) and the app is started once more (`f7_start_retried`)"""
    for attempt in range(2):
        try:
            ctx.start_app()
        except HarnessError:
            if attempt:
                raise
            ctx.dev.stopped_pids.update(ctx.dev.pids())
            ctx.measure['f7_start_retried'] = ctx.measure.get('f7_start_retried', 0) + 1
            time.sleep(3)
            continue
        return ctx.wait_for(lambda its: wizard_page(its) or None, 90)


# --- the wizard -------------------------------------------------------------------------------------------------------
_PAGE = re.compile(r'^(WC[A-Za-z]+)(_QML|$)')


def on_screen(its, it) -> bool:
    """a page of the wizard's SwipeView on screen: its left edge inside the window's left half (the pages behind it lie a
    window's width away)"""
    w = its[0]['rect'][2] if its and its[0].get('rect') else 0
    r = it.get('rect')
    return bool(r) and r[2] > 0 and -r[2] / 2 < r[0] < w / 2


def page_root(its, page):
    """the index of the wizard page `page` on screen, or None"""
    for i, it in enumerate(its):
        m = _PAGE.match(it.get('class') or '')
        if m and m.group(1) == page and on_screen(its, it):
            return i
    return None


def wizard_page(its):
    """the wizard page on screen (a SwipeView keeps the pages behind it off screen)"""
    for it in its:
        m = _PAGE.match(it.get('class') or '')
        if m and on_screen(its, it):
            return m.group(1)
    return None


def in_page(its, page) -> range:
    r = page_root(its, page)
    return range(0) if r is None else range(r + 1, r + 1 + len(subtree(its, r)))


def wait_page(ctx, name, timeout=30):
    if not ctx.wait_for(lambda its: wizard_page(its) == name or None, timeout, step=0.5):
        raise HarnessError(f'Ф7 wizard: no page {name} (on {wizard_page(ctx.tree())})')
    time.sleep(WIZARD_SETTLE_S)


def tap_wizard(ctx, label):
    """the wizard's «Next» / «Finish» (M3Button), once enabled"""
    def ready(its):
        return [i for i in find(its, text=label) if its[i].get('class', '').startswith('M3Button')
                and its[i].get('enabled', True)] or None
    if not ctx.wait_for(ready, 30, step=0.5):
        raise HarnessError(f'Ф7 wizard: «{label}» never enabled on {wizard_page(ctx.tree())}')
    its = ctx.tree()
    ctx.tap_item(its[ready(its)[-1]])


def field(its, page):
    """the first text field inside the page on screen"""
    for j in in_page(its, page):
        if 'TextField' in its[j].get('class', '') or 'TextInput' in its[j].get('class', ''):
            return j
    return None


def type_into(ctx, page, idx_of, text, masked=False):
    """digits and letters by `adb input text` into a field, read back (its text, or the masked length) — and read again
    once the keyboard is down: Gboard re-composes a word it deleted letter by letter and commits it at the Back that
    hides the keyboard (measured 13.12: «wallet_1» erased to «walle», «w1» typed, then «w1walle»), so the field is
    emptied by select-all and Delete first; ≤ 3 typings"""
    def read(its):
        i = idx_of(its)
        if i is None:
            return None
        return its[i].get('displayText', '') if masked else its[i].get('text', '')

    def good(got):
        return got is not None and ((len(got) == len(text)) if masked else (got == text))
    for attempt in range(3):
        its = ctx.tree()
        i = idx_of(its)
        if i is None:
            raise HarnessError(f'Ф7 wizard: no field on {page}')
        ctx.tap_item(its[i])
        time.sleep(0.8)
        ctx.dev.shell('input keycombination 113 29', check=False)      # CTRL+A
        ctx.dev.keyevent('67')
        ctx.dev.keyevent('123')                 # KEYCODE_MOVE_END, then Delete for whatever select-all left
        for _ in range(16):
            ctx.dev.keyevent('67')
        ctx.dev.input_text(text)
        time.sleep(0.8)
        # measured 13.12 (smoke 8d24bf912-20261213-040651): Gboard holds the typed letters as its composing text — the
        # field's `text` is still empty, only `displayText` shows them — until the keyboard goes down and commits them
        ctx.dev.keyevent('4')                   # the keyboard down: the composing text committed
        time.sleep(1.0)
        if good(read(ctx.tree())):
            if attempt:
                ctx.measure['f7_field_retyped'] = ctx.measure.get('f7_field_retyped', 0) + attempt
            return
    raise HarnessError(f'Ф7 wizard: the field on {page} never held the text typed')


def restore_wizard(ctx, words=None):
    """WCWalletName (w1) → WCWalletType → WCKeystoreType («I already have a seed») → WCHaveSeed (the seed, in its window)
    → WCEnterExt → WCWalletPassword (twice) → Finish; ends when the restored wallet shows Home or the restore step.
    `words`: the seed typed (BR-644, S26: a seed of its own run); None — the stand's W1"""
    from .runner import WALLET
    wait_page(ctx, 'WCWalletName')
    type_into(ctx, 'WCWalletName', lambda its: field(its, 'WCWalletName'), WALLET)
    tap_wizard(ctx, 'Next')
    wait_page(ctx, 'WCWalletType')
    tap_wizard(ctx, 'Next')
    wait_page(ctx, 'WCKeystoreType')
    its = ctx.tree()
    have = [i for i in find(its, text='I already have a seed')]
    if not have:
        raise HarnessError('Ф7 wizard: no «I already have a seed»')
    ctx.tap_item(its[have[-1]])
    time.sleep(0.8)
    tap_wizard(ctx, 'Next')
    with seed_window(ctx):
        wait_page(ctx, 'WCHaveSeed')
        type_seed(ctx, words)
        tap_wizard(ctx, 'Next')
        wait_page(ctx, 'WCEnterExt')
        tap_wizard(ctx, 'Next')
        wait_page(ctx, 'WCWalletPassword')
        pw = ctx.stand.password

        def nth(n):
            def idx(its):
                got = [j for j in in_page(its, 'WCWalletPassword') if 'TextField' in its[j].get('class', '')]
                return got[n] if len(got) > n else None
            return idx
        type_into(ctx, 'WCWalletPassword', nth(0), pw, masked=True)
        type_into(ctx, 'WCWalletPassword', nth(1), pw, masked=True)
        tap_wizard(ctx, 'Finish')
        got = ctx.wait_for(lambda its: find(its, name='homePartOnchain') or find(its, name=RESTORE_PAGE) or None, 120)
        if not got:
            raise HarnessError('Ф7 wizard: neither Home nor the restore step 120 s after «Finish»')
    ctx.unlocked = True
    ctx.check_wallet_path()


# --- the seed and its window ------------------------------------------------------------------------------------------
@contextlib.contextmanager
def seed_window(ctx):
    """the seed entry window (plan v2 Р2): seed words are allowed inside the WCHaveSeed page while it is open. Each window
    opens its own slot in `seed_window_flag_secure`, None until check_flag_secure reads Android's flag in it: the flag is
    kept per window, in the order the windows opened, and judged at the session's end (runner.seed_window_errors)"""
    ctx.measure.setdefault('seed_window_flag_secure', []).append(None)
    ctx.seed_window = {'page': 'WCHaveSeed'}
    try:
        yield
    finally:
        ctx.seed_window = None


def keyboard(its) -> dict:
    """the app's seed keyboard: {letter: the key label's item index} inside the M3SeedKeyboard item"""
    roots = [i for i in in_page(its, 'WCHaveSeed') if (its[i].get('class') or '').startswith('M3SeedKeyboard')]
    if not roots:
        return {}
    r = roots[-1]
    out = {}
    for j in range(r + 1, r + 1 + len(subtree(its, r))):
        t = its[j].get('text') or ''
        if len(t) == 1 and t.isalpha() and t.islower():
            out.setdefault(t, j)
    return out


def seed_text(its) -> str:
    """the seed field's text inside the WCHaveSeed page (TextArea)"""
    for j in in_page(its, 'WCHaveSeed'):
        if 'TextArea' in its[j].get('class', ''):
            return its[j].get('text') or ''
    return ''


def chip(its, word):
    """the suggestion chip that reads exactly `word` (inside the keyboard's strip: the WCHaveSeed page)"""
    for j in in_page(its, 'WCHaveSeed'):
        if its[j].get('text') == word and 'Chip' in its[j].get('class', ''):
            return j
    return None


def type_seed(ctx, words=None):
    """the stand's seed on the app's keyboard: each word's letters by their keys, closed by its chip; the field read back
    after each word (≤ 2 tries a word, the word removed by «word» before a retry); the window flag checked after the
    first word"""
    words = list(ctx.stand.seed_words if words is None else words)
    its = ctx.tree()
    keys = keyboard(its)
    if len(keys) < 26:
        raise HarnessError(f'Ф7 seed: the app\'s keyboard shows {len(keys)} letter keys')
    pos = {k: ctx.mapper.physical(*center(its[i])) for k, i in keys.items()}
    for n, word in enumerate(words):
        for attempt in range(2):
            for ch in word:
                ctx.dev.tap(*pos[ch])
                time.sleep(0.12)
            time.sleep(0.4)
            its = ctx.tree()
            c = chip(its, word)
            if c is not None:
                ctx.tap_item(its[c])
                time.sleep(0.5)
            got = seed_text(ctx.tree()).split()
            if got == words[:n + 1]:
                break
            ctx.measure['seed_word_retyped'] = ctx.measure.get('seed_word_retyped', 0) + 1
            delete_word(ctx, got, words[:n])
        else:
            raise HarnessError(f'Ф7 seed: word {n + 1} never arrived whole')
        if n == 0:
            check_flag_secure(ctx)
            if not ctx.measure.get('f7_seed_page_recorded'):
                ctx.measure['f7_seed_page_recorded'] = ctx.save_evidence('f7-seed-page', screenshot=False)


def delete_word(ctx, got, keep):
    """the «word» key until the field holds `keep` again (≤ 4 presses)"""
    for _ in range(4):
        if got == keep:
            return
        its = ctx.tree()
        idx = [i for i in find(its, text='word')]
        if not idx:
            raise HarnessError('Ф7 seed: no «word» key')
        ctx.tap_item(its[idx[-1]])
        time.sleep(0.4)
        got = seed_text(ctx.tree()).split()
    if got != keep:
        raise HarnessError('Ф7 seed: the field could not be brought back to the words before')


def window_flags(dump: str, pkg=PKG):
    """`dumpsys window windows`: the `fl=` flags of the package's activity window, or None when there is none"""
    blocks = re.split(r'\n(?=\s*Window #\d+ )', dump)
    for b in blocks:
        head = b.strip().split('\n', 1)[0]
        if f' {pkg}/' not in head:
            continue
        m = re.search(r'\bfl=([A-Z_ |0-9x]+)', b)
        if m:
            return m.group(1).split()
    return None


def check_flag_secure(ctx):
    """plan v2 Р2 (E5): Android's own flag of the app's window while the seed is typed — FLAG_SECURE (`SECURE` among
    its `fl=`) — written into the open window's own slot of `seed_window_flag_secure` (seed_window); a later read in the
    same window never turns a False back. A False in any window is a verdict error (runner.seed_window_errors)"""
    slots = ctx.measure.get('seed_window_flag_secure')
    if not getattr(ctx, 'seed_window', None) or not slots:
        raise HarnessError('Ф7 seed: the window flag read outside a seed entry window')
    dump = ctx.dev.shell('dumpsys window windows', check=False)
    flags = window_flags(dump)
    if not ctx.measure.get('f7_window_dump_recorded'):
        block = [b for b in re.split(r'\n(?=\s*Window #\d+ )', dump) if f' {PKG}/' in b.strip().split('\n', 1)[0]]
        ctx.write_text('f7-dumpsys-window.txt', '\n'.join(block) or dump)
        ctx.measure['f7_window_dump_recorded'] = 'f7-dumpsys-window.txt'
    if flags is None:
        ctx.write_text('f7-dumpsys-window.txt', dump)
        raise HarnessError('Ф7 seed: no window of the app with `fl=` in `dumpsys window windows`')
    secure = 'SECURE' in flags
    slots[-1] = secure if slots[-1] is None else (slots[-1] and secure)


# --- the restore step and its imports -----------------------------------------------------------------------------
def restore_page(its):
    idx = find(its, name=RESTORE_PAGE)
    return idx[0] if idx else None


def step_read(its) -> dict:
    """the restore page's title, its source rows and whether it shows the «come back» line"""
    p = restore_page(its)
    if p is None:
        return {'page': False, 'title': None, 'rows': [], 'line': False}
    sub = [p] + list(range(p + 1, p + 1 + len(subtree(its, p))))
    rows = [its[i].get('text') for name in ('channelBackupRestoreFile', 'channelBackupRestorePaste',
                                            'channelBackupRestoreScan') for i in find(its, name=name) if i in sub]
    return {'page': True, 'title': its[p].get('title'), 'rows': rows,
            'line': any(its[i].get('text') == safety.STEP_LATER_LINE for i in sub)}


FLICKABLES = ('QQuickFlickable', 'QQuickListView', 'QQuickGridView', 'Flickable_QMLTYPE', 'ListView_QMLTYPE',
              'GridView_QMLTYPE')


def viewport(its, i):
    """the scene rect [x, y, w, h] the item `i` can be seen in: its nearest Flickable ancestor's (a ListView is one) —
    what scrolls out of it is clipped or covered (BR-578: CloseChannelDialog's Flickable ends where its button bar
    begins); None: no Flickable holds it"""
    d = its[i]['depth']
    for a in range(i - 1, -1, -1):
        if its[a]['depth'] < d:
            d = its[a]['depth']
            if its[a].get('class', '').startswith(FLICKABLES) and its[a].get('rect'):
                return its[a]['rect']
    return None


def in_window(ctx, name, tries=8):
    """scrolls until the centre of the item named `name` (where the tap lands) lies inside the window — between the top
    bar and the window's bottom edge, a pushed page has no navigation bar (places.visible's bounds are the tabs' pages') —
    AND inside its Flickable's own area (viewport: BR-578, a row under a dialog's button bar is inside the window but its
    tap lands on the bar), or the page stops moving (a Flickable at its bound) with the item inside; returns (items,
    index). Never inside: a harness error naming where the centre is and the area it must be in"""
    last, where = None, 'not in the tree'
    for _ in range(tries):
        its = ctx.tree()
        idx = find(its, name=name)
        h = its[0]['rect'][3] if its and its[0].get('rect') else 866
        if idx:
            x, y, w, hh = its[idx[-1]]['rect']
            mid = y + hh / 2
            top, bottom = places.WINDOW_TOP, h - 8
            vp = viewport(its, idx[-1])
            if vp:
                top, bottom = max(top, vp[1]), min(bottom, vp[1] + vp[3] - 8)
            where = f'its centre at y {mid:g}, the area it can be tapped in y {top:g}–{bottom:g}'
            if top < mid < bottom:
                return its, idx[-1]
            if last == its[idx[-1]]['rect']:
                break
            last = its[idx[-1]]['rect']
            ctx.dev.shell('input swipe 540 1500 540 900 400' if mid >= bottom else 'input swipe 540 900 540 1500 400')
        else:
            ctx.dev.shell('input swipe 540 1700 540 700 500')
        time.sleep(1.2)
    raise HarnessError(f'{name} never came into the window ({where})')


def still_rect(ctx, name, bound=10.0):
    """plan v3 Р1 п. 9: the tree once the item named `name` lies inside the window (in_window) and has the same rectangle
    on two snapshots 0.5 s apart"""
    prev, t0 = None, time.time()
    while time.time() - t0 < bound:
        its, i = in_window(ctx, name)
        r = its[i]['rect']
        if r == prev:
            return its, i
        prev = r
        time.sleep(0.5)
    raise HarnessError(f'Ф7: «{name}» never held still in {bound:.0f} s')


def tap_named(ctx, name):
    its, i = still_rect(ctx, name)
    ctx.tap_item(its[i])


def round_of_tabs(ctx):
    """plan v3 S21 + G1: Settings → Wallet, a positive event after the step's Qt.callLater; a restore page over Home
    is answered (returned True) instead of a harness error; False: Home after the round, no page"""
    for label in ('Settings', 'Wallet'):
        if restore_page(ctx.tree()) is not None:
            return True
        try:
            places.nav(ctx, label)
        except HarnessError:
            if restore_page(ctx.tree()) is not None:
                return True
            raise
    return restore_page(ctx.tree()) is not None


def open_file(ctx, name: str, adding: bool):
    """the restore page's «Open a backup file» (after «Add another backup» for a second file: it shows the sources again)
    → DocumentsUI → Download → the file; the choice proved by the persisted READ grant of its document (plan v3 Р1 п. 9,
    F5)"""
    if adding:
        # measured 13.12 (smoke 11ac1c82d-20261213-082024): the first press on «Add another backup» after DocumentsUI
        # returned changed nothing (the row still there, no source shown); pressed again, ≤ 3 presses, each repeat counted
        for press in range(3):
            tap_named(ctx, 'channelBackupRestoreAdd')
            if ctx.wait_for(lambda its: find(its, name='channelBackupRestoreFile') or None, 8):
                break
            ctx.measure['f7_add_pressed_again'] = ctx.measure.get('f7_add_pressed_again', 0) + 1
        else:
            raise HarnessError('Ф7: no «Open a backup file» after 3 presses on «Add another backup»')
    tap_named(ctx, 'channelBackupRestoreFile')
    time.sleep(2)
    places.open_in_download(ctx, name)
    uri = safety.download_uri(name)
    t0 = time.time()
    while time.time() - t0 < 20:
        g = safety.uri_grants(ctx.dev.shell('dumpsys activity permissions', check=False))
        if g.get(uri, 0) & 1:
            return
        time.sleep(1)
    raise HarnessError(f'Ф7: no persisted read grant of {name} after it was chosen')


def import_copies(ctx, keys) -> dict:
    """the restore step (on screen) imports the copies `keys` in order; returns {'found': the title, 'rows': count}; the
    step left with its «Later»/«Close»; Home reached"""
    names = put_copies(ctx, keys)
    if not ctx.wait_for(lambda its: restore_page(its) is not None or None, 30):
        raise HarnessError('Ф7: no restore step to import the copies on')
    found = None
    for n, name in enumerate(names):
        open_file(ctx, name, adding=n > 0)
        got = ctx.wait_for(lambda its: (find(its, name='channelBackupRestoreFound')
                                        and len(find(its, name='channelBackupRestoreFileRow')) == n + 1) or None, 60)
        if not got:
            raise HarnessError(f'Ф7: no «… channel(s) in the backup» with {n + 1} backup file(s) listed after {name}')
        time.sleep(2)
    its = ctx.tree()
    idx = find(its, name='channelBackupRestoreFound')
    found = its[idx[0]].get('text') if idx else None
    rows = len(find(its, name='channelBackupRestoreRow'))
    tap_named(ctx, LATER)
    if not ctx.wait_for(lambda its: find(its, name='homePartOnchain') or None, 30):
        raise HarnessError('Ф7: Home did not come back after the restore step')
    return {'found': found, 'rows': rows}


# --- Ci for S22/S23 ---------------------------------------------------------------------------------------------------
def funding_unspent(point: str) -> bool:
    txid, n = point.split(':')
    return rpc('gettxout', txid, int(n), True) is not None


def ci_alive(ctx):
    def alive(e):
        try:
            ctx.stand.c[e['i']].call('getinfo', timeout=10)
            return True
        except HarnessError:
            return False
    return alive


def mine(n=1):
    rpc('generatetoaddress', n, rpc('getnewaddress', wallet='miner'))


def spender(outpoint: str):
    """the transaction bitcoind holds spending `outpoint` (mempool included): its txid, or None"""
    txid, n = outpoint.split(':')
    got = rpc('gettxspendingprevout', [{'txid': txid, 'vout': int(n)}])
    return got[0].get('spendingtxid') if got else None


def sweep_read(outpoint: str) -> dict:
    """{'outpoint', 'spender' (verbose, or None), 'outputs_ismine'} for safety.judge_penalty"""
    s = spender(outpoint)
    tx, mine_map = None, []
    if s:
        tx = rpc('getrawtransaction', s, True)
        for o in tx['vout']:
            a = o['scriptPubKey'].get('address')
            mine_map.append((a, bool(a) and bool(rpc('getaddressinfo', a, wallet='w1watch')['ismine'])))
    return {'outpoint': outpoint, 'spender': tx, 'outputs_ismine': mine_map}

