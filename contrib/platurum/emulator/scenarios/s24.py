"""S24 amount-btc-gboard (BR-618, track amount-btc, plan v2 S24 + check edits E6, R7): bitcoins typed on Gboard into the
sat field of «Create Invoice» are requested and paid as bitcoins.

Stand Ф1. The app's language en_UK, the unit sat (the stand's config). Path: Home → Receive → a tap on the amount field
→ «0», «.», «0», «0», «0», «5» TAPPED on Gboard's keys (uiautomator --windows, no limit on a key's label) → the probe's
tree: the badge «= 50 000 sat» → Gboard's action key («Next»; measured on the base: editingFinished, then the focus
leaves) → the field read at once → «Lightning» → the request page → a tap on its QR → its bolt11, judged first → only a
request of the expected amount is paid by B.
Expected values by hand: 0.0005 BTC = 50 000 sat (the order's own trap, BR-618: «0,0005» is 50 000 sat, never 5 nor
500 000); a bolt11 of 50 000 sat on regtest starts «lnbcrt500u1» (500 micro-bitcoins, the shortest multiplier); B's
side, read settled, is the side before − 50 000 (a direct channel).
Fix round 1 (16.12, the prove of 9d15adddf): B's side of the stand's channel is 500 000 sat (Ф1: 0.005 BTC pushed)
less its reserve (1 % of 0.02 BTC = 20 000 sat), and prove pays in up to four runs (the baseline, the qml fault — its
request is still of the right amount —, and the run after each revert): with 150 000 sat a run the fourth payment
found 50 000 sat on B's side and failed («green after: red»). 50 000 sat a run leaves room for all of them. And a
request of another amount is a red of `s24.request.amount` read from its bolt11 — never paid (a request without an
amount, as under s24-fraction-as-sat, made B's lnpay refuse with «Missing amount»: a harness error, not the red the
fault owes).
Named checks:
  s24.after_next      — right after the action key, before any other touch: the field shows «50 000» and no badge
                        is visible ← fault s24-no-conversion [qml] (the field never puts the sats in on editingFinished
                        or on the focus leaving);
  s24.request.amount  — the bolt11 is of 50 000 sat and B's side moved by 50 000 ← fault s24-fraction-as-sat [py]
                        (QEConfig.typedFractionIsBtc answers False: the fraction is read as a fraction of a sat — the
                        request has no amount at all, judged from its bolt11, unpaid).
Diagnostics: the badge's text before the action key; the keys Gboard shows; R7 — the same typing on Gboard ru-RU (the
device's locale by adb root + setprop + reboot, the app's language still en_UK) and its action key «Следующая клавиша»:
the field right after it (recorded, not judged).
"""
import json
import re
import time

from emutest import away, places
from emutest.device import HarnessError, find
from emutest.runner import Check

ID = 'S24'
TITLE = 'amount-btc-gboard'
FAULTS = {'s24-no-conversion': 's24.after_next', 's24-fraction-as-sat': 's24.request.amount'}
STIMULI = ()
SETTLES_B = True
TYPED = '0.0005'
SAT = 50_000
BOLT11_PREFIX = 'lnbcrt500u1'
BADGE = '= 50 000 sat'
SHOWN = '50 000'   # the field after the action key (the app's groups, spaces normalized)
ACTION_KEYS = ('Next', 'Следующая клавиша', 'Done', 'Готово')
DELETE_KEYS = ('Delete', 'Удалить')
_BOLT11 = re.compile(r'^lnbcrt[0-9a-z]+$', re.I)


def norm(text):
    """the app's no-break spaces as spaces"""
    return (text or '').replace(' ', ' ').replace(' ', ' ').strip()


def keys(ctx):
    """Gboard's keys by label (content-desc, else text), any length — {label: (x, y)} in physical pixels"""
    out = {}
    for n in places.uia_nodes(ctx):
        if n['pkg'] == places.IME_PKG:
            label = n['desc'] or n['text']
            if label:
                out.setdefault(label, n['center'])
    return out


def field(ctx):
    its = ctx.tree()
    i = away.amount_field(its)
    if i is None:
        raise HarnessError('S24: no amount field of «Create Invoice»')
    return its, i


def badge(its):
    """the text of the badge shown (in the field or on the line under it), or None"""
    for name in ('amountBtcBadge', 'amountBtcBadgeBelow'):
        idx = [i for i in find(its, name=name) if its[i].get('visible', True)]
        if idx:
            return its[idx[0]].get('text', '')
    return None


def open_and_type(ctx):
    ctx.ensure_home()
    its = ctx.tree()
    r = find(its, name='homeReceive')
    if not r:
        raise HarnessError('S24: no homeReceive on Home')
    ctx.tap_item(its[r[0]])
    if not ctx.wait_for(lambda its: away.amount_field(its) is not None, 20):
        raise HarnessError('S24: no amount field after Receive')
    its, i = field(ctx)
    ctx.tap_item(its[i])
    time.sleep(2.0)
    kmap = keys(ctx)
    ctx.measure.setdefault('S24', {})['keys'] = sorted(kmap)
    # the field emptied first (a dialog left by an earlier run may keep its text: smoke's retry, measured 16.12)
    delete = next((k for k in DELETE_KEYS if k in kmap), None)
    if delete is None:
        raise HarnessError(f'S24: no Delete key on Gboard ({sorted(kmap)})')
    for _ in range(16):
        ctx.dev.tap(*kmap[delete])
        time.sleep(0.1)
    time.sleep(0.5)
    for ch in TYPED:
        if ch not in kmap:
            raise HarnessError(f'S24: Gboard key «{ch}» not found by uiautomator ({sorted(kmap)})')
        ctx.dev.tap(*kmap[ch])
        time.sleep(0.4)
    time.sleep(1.0)
    its, i = field(ctx)
    return kmap, {'text': its[i].get('displayText', its[i].get('text')), 'badge': badge(its)}


def press_action(ctx, kmap):
    key = next((k for k in ACTION_KEYS if k in kmap), None)
    if key is None:
        raise HarnessError(f'S24: no action key on Gboard ({sorted(kmap)})')
    ctx.dev.tap(*kmap[key])
    time.sleep(1.5)
    its, i = field(ctx)
    return {'key': key, 'text': its[i].get('displayText', its[i].get('text')), 'badge': badge(its)}


def request_bolt11(ctx):
    away.tap_text(ctx, 'Lightning')
    if not ctx.wait_for(lambda its: find(its, cls='M3QRImage') or None, 30):
        raise HarnessError('S24: no request page (QR) after Lightning')
    its = ctx.tree()
    ctx.tap_item(its[find(its, cls='M3QRImage')[0]])
    got = ctx.wait_for(lambda its: [t for t in away.texts(its) if _BOLT11.match(t)] or None, 10)
    if not got:
        raise HarnessError('S24: the request page shows no bolt11 after a tap on its QR')
    return got[0].lower()


_RU_DONE = []   # R7 runs once per load of this file (the smoke; prove's baseline — the module is loaded once there)


def app_language_en(ctx):
    """the app keeps English on a Russian device (the harness unlocks W1 by its English texts): the app stopped, its
    config's language en_UK"""
    ctx.dev.force_stop()
    for rel in ('files/data/config', 'files/data/regtest/config'):
        body = ctx.dev.get(rel)
        if body is None:
            raise HarnessError(f'S24: no {rel} on the device')
        cfg = json.loads(body)
        cfg['language'] = 'en_UK'
        ctx.dev.put(rel, json.dumps(cfg).encode())


def ru_action_key(ctx):
    """R7 (diagnostic): Gboard ru-RU — the same typing, its action key, the field right after it. The device stays
    Russian afterwards (prove's later runs type on Gboard ru: the same digit and point keys, the action key by its
    Russian label); the app stays English"""
    app_language_en(ctx)
    ctx.dev.adb('root', timeout=60, check=False)
    time.sleep(3)
    ctx.dev.adb('wait-for-device', timeout=60, check=False)
    ctx.dev.shell('setprop persist.sys.locale ru-RU', check=False)
    ctx.reboot()
    ctx.boot()
    try:
        kmap, typed = open_and_type(ctx)
        after = press_action(ctx, kmap)
        return {'typed': typed, 'after': after}
    finally:
        away.back_home(ctx)


def run(ctx):
    b = ctx.stand.b
    ctx.ensure_home()
    ctx.ln_gate()
    before = b.balance_sat()
    checks = []
    kmap, typed = open_and_type(ctx)
    ctx.measure['S24']['typed'] = typed
    checks.append(Check('s24.badge', norm(typed['badge']) == BADGE and typed['text'] == TYPED,
                        f'typed «{TYPED}»: the field {typed["text"]!r}, the badge {typed["badge"]!r}', diagnostic=True))
    after = press_action(ctx, kmap)
    ctx.measure['S24']['after_next'] = after
    ok = norm(after['text']) == SHOWN and after['badge'] is None
    checks.append(Check('s24.after_next', ok, '' if ok else
                        f"after «{after['key']}»: expected the field «{SHOWN}» and no badge, got {after['text']!r} and "
                        f"the badge {after['badge']!r}"))
    bolt11 = request_bolt11(ctx)
    ctx.measure['S24']['bolt11_prefix'] = bolt11[:len(BOLT11_PREFIX) + 2]
    # (fix round 1) the request's amount is read from its bolt11 first: a request of another amount (none at all
    # included) is the red of this check, and B never pays it
    paid, moved, why = None, None, ''
    try:
        if bolt11.startswith(BOLT11_PREFIX):
            r = b.lnpay(bolt11, timeout=60)
            paid = bool(r.get('success'))
            why = '' if paid else f", B's last log line {(r.get('log') or [''])[-1:]!r}"
    finally:
        away.back_home(ctx)
    if paid:
        moved = before - b.balance_sat()
    ok = bolt11.startswith(BOLT11_PREFIX) and moved == SAT
    checks.append(Check('s24.request.amount', ok, '' if ok else
                        f'expected a request of {SAT} sat (a bolt11 «{BOLT11_PREFIX}…») paid with B\'s side − {SAT}, '
                        f'got «{bolt11[:20]}…» (paid only when of {SAT} sat): paid {paid}, B moved by {moved}{why}'))
    if not _RU_DONE:   # R7 once, in the smoke and prove's baseline (not under a fault)
        _RU_DONE.append(True)
        try:
            ctx.measure['S24']['ru'] = ru_action_key(ctx)
        except HarnessError as e:
            ctx.measure['S24']['ru'] = {'error': str(e)}
        checks.append(Check('s24.ru_after_next', True, json.dumps(ctx.measure['S24']['ru'], ensure_ascii=False)[:600],
                            diagnostic=True))
    return checks
