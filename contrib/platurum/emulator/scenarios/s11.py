"""S11 open-gate-waits-for-file (inventory §4 В, P1; BR-259; brief acceptance 1–3; plan v2 D5 + checks E3, recheck E12;
critic §2h, §3.4): an opening of a channel goes to the network only once the backup holding it is in every ticked file;
when a file cannot be written, nothing leaves the wallet.

Stand Ф1 (+ the top-up, D6). A place must exist (none → one made as in S10, «Yes»). Positive path first (the gate needs
EVERY ticked place written, so the refusal comes last): Channels → Open Channel → `<B>@10.0.2.2:9735` typed (digits
`input text`, a–f Gboard taps, `@:.` `input text`; read back, ≤ 3 retypes) → Connect → 1 000 000 sat → «Open
Channel...» → «Open Channel» → «Open Lightning channel?» Yes → «Success!»; mine 3.
Refusal (the DETERMINISTIC path of critic §3.4): a snapshot of W1's unspent outpoints (bitcoind's watch-only wallet
`w1watch`), every file of Download moved out, the same opening again. The held opening is PRODUCED (E3): B lists a channel
from W1 beyond the known ones within 60 s, else a harness error — its funding txid F is known to B before W1 could send.
«Cancel opening» → «Opening cancelled. Your funds have not moved.»; read 1. The files moved back; the app restarted (E12:
a cancel that kept the gate's mark would be sent by the restart's scan); B pays a 300 sat request made in the app (one
backup round); read 2.
Named check: s11.mempool.empty ← fault s11-gate-no-hold [py] (lnworker: the opening sent at once instead of gate.hold) —
in BOTH reads: every snapshot outpoint unspent (mempool included), F neither in the mempool nor in the chain, «Cancel
opening» was there to tap and «Opening cancelled» followed (safety.judge_held_opening).
Diagnostics: the positive path's order — the files' change and the funding's arrival in the mempool, polled every 0.2 s
(a cross-check, never the proof: §3.4); the new channel (from B) in the files by the pinned decoder; the window's texts.
"""
import time

from emutest import away, places, safety
from emutest.device import HarnessError, find
from emutest.runner import Check
from emutest.stand import RpcError, rpc

ID = 'S11'
TITLE = 'open-gate-waits-for-file'
FAULTS = {'s11-gate-no-hold': 's11.mempool.empty'}
STIMULI = ()
SETTLES_B = True
OPEN_SAT = 1_000_000
PAY_SAT = 300
MOVED = '/data/local/tmp/s11-places'
CANCELLED = 'Opening cancelled. Your funds have not moved.'


def mine(n):
    rpc('generatetoaddress', n, rpc('getnewaddress', wallet='miner'))


def has_place(ctx) -> bool:
    """a file of Download whose document the app holds a persisted grant for"""
    g = safety.uri_grants(ctx.dev.shell('dumpsys activity permissions', check=False))
    return any(g.get(safety.download_uri(n), 0) & 3 == 3 for n in places.downloads(ctx))


def buttons(its, label):
    return [i for i in find(its, text=label) if 'Button' in its[i].get('class', '') and its[i].get('enabled', True)]


def tap_button(ctx, label, timeout=20):
    got = ctx.wait_for(lambda its: buttons(its, label) or None, timeout, step=0.5)
    if not got:
        raise HarnessError(f'S11: no «{label}»')
    its = ctx.tree()
    ctx.tap_item(its[buttons(its, label)[-1]])


def uri_field(its):
    idx = [i for i, it in enumerate(its) if 'TextArea' in it.get('class', '') and
           it.get('placeholderText') == 'Paste or scan node uri/pubkey']
    return idx[0] if idx else None


def open_dialog(ctx, connect: str):
    """Channels → Open Channel → the connect string typed and read back → Connect → the amount → the fee dialog's
    «Open Channel» → «Open Lightning channel?» answered (its Yes is tapped by the caller, who watches what follows)"""
    places.leave_page(ctx)
    places.nav(ctx, 'Channels')
    tap_button(ctx, 'Open Channel')
    if not ctx.wait_for(lambda its: uri_field(its) is not None, 15):
        raise HarnessError('S11: the Open Channel dialog has no URI field')
    for attempt in range(3):
        its = ctx.tree()
        ctx.tap_item(its[uri_field(its)])
        time.sleep(1.2)
        kmap = places.gboard_keys(ctx)
        if attempt:
            for _ in range(len(connect) + 10):
                ctx.dev.tap(*kmap['Delete'])
                time.sleep(0.05)
        places.type_mixed(ctx, kmap, connect)
        time.sleep(1)
        its = ctx.tree()
        if (its[uri_field(its)].get('text') or '') == connect:
            if attempt:
                ctx.measure.setdefault('s11_retyped', 0)
                ctx.measure['s11_retyped'] += attempt
            break
    else:
        raise HarnessError('S11: the connect string never arrived whole in 3 tries')
    ctx.dev.keyevent('4')                         # the keyboard down
    time.sleep(1)
    tap_button(ctx, 'Connect')
    if not ctx.wait_for(lambda its: [i for i, it in enumerate(its) if (it.get('text') or '').startswith('Connected to')], 30):
        raise HarnessError('S11: B not connected from the dialog')
    its = ctx.tree()
    amt = [i for i, it in enumerate(its) if it.get('placeholderText') == 'Amount' and 'TextField' in it.get('class', '')]
    ctx.tap_item(its[amt[0]])
    time.sleep(1)
    ctx.dev.input_text(str(OPEN_SAT))
    time.sleep(1)
    ctx.dev.keyevent('4')
    time.sleep(1)
    tap_button(ctx, 'Open Channel...')
    tap_button(ctx, 'Open Channel')
    if not ctx.wait_for(lambda its: find(its, text='Open Lightning channel?'), 20):
        raise HarnessError('S11: no «Open Lightning channel?»')


def funding_seen(txid):
    if txid in rpc('getrawmempool'):
        return 'mempool'
    try:
        rpc('getrawtransaction', txid, True)
        return 'chain'
    except RpcError:
        return None


def spent(snapshot):
    out = []
    for o in snapshot:
        t, n = o.split(':')
        if rpc('gettxout', t, int(n), True) is None:
            out.append(o)
    return out


def b_points(st) -> set:
    return {c['channel_point'] for c in st.b.call('list_channels')}


def positive(ctx, st, connect, checks):
    known = b_points(st)
    before_files = places.downloads(ctx)
    mp0 = set(rpc('getrawmempool'))
    open_dialog(ctx, connect)
    tap_button(ctx, 'Yes')
    order, t0 = {}, time.time()
    while time.time() - t0 < 30 and len(order) < 2:
        if 'file' not in order and places.downloads(ctx) != before_files:
            order['file'] = round(time.time() - t0, 1)
        if 'mempool' not in order and set(rpc('getrawmempool')) - mp0:
            order['mempool'] = round(time.time() - t0, 1)
        time.sleep(0.2)
    ok = ctx.wait_for(lambda its: find(its, text='Success!'), 60)
    new = sorted(b_points(st) - known)
    ids = set()
    for name in places.downloads(ctx):
        ids |= set(st.decode(ctx.dev.adb('exec-out', f"cat '{places.DOWNLOAD}/{name}'", check=False)).get('ids') or [])
    chan_ids = [c['channel_id'] for c in st.b.call('list_channels') if c['channel_point'] in new]
    checks += [Check('s11.positive.order', 'file' in order and order['file'] <= order.get('mempool', 1e9),
                     f'first seen (s after Yes): {order}', diagnostic=True),
               Check('s11.positive.success', bool(ok), f'«Success!» {"shown" if ok else "not shown"}; B gained {new}',
                     diagnostic=True),
               Check('s11.positive.in_file', bool(chan_ids) and all(c in ids for c in chan_ids),
                     f'the new channel {chan_ids} in the place files (v1.0.3 decoder)', diagnostic=True)]
    if ok:
        tap_button(ctx, 'Ok')
    mine(3)


def run(ctx):
    st = ctx.stand
    ctx.ensure_home()
    ctx.ln_gate()
    if not has_place(ctx):
        places.open_page(ctx)
        places.add_file(ctx, synced=True)
        places.leave_page(ctx)
    connect = f'{st.f1["b_node"]}@10.0.2.2:{st.f1["b_ln_port"]}'
    checks = []
    positive(ctx, st, connect, checks)
    # the refusal: the held opening produced, cancelled, read twice
    snapshot = st.w1_unspent()
    known = b_points(st)
    names = list(places.downloads(ctx))
    ctx.dev.shell(f'mkdir -p {MOVED} && mv {places.DOWNLOAD}/* {MOVED}/', check=False)
    if places.downloads(ctx):
        raise HarnessError('S11: the place files could not be moved out')
    open_dialog(ctx, connect)
    tap_button(ctx, 'Yes')
    held, t0 = [], time.time()
    while time.time() - t0 < 60 and not held:
        held = sorted(b_points(st) - known)
        time.sleep(0.5)
    if len(held) != 1:
        raise HarnessError(f'S11: B lists {len(held)} new channels from W1 after the opening (the held one not produced)')
    f_txid = held[0].split(':')[0]
    got = ctx.wait_for(lambda its: buttons(its, 'Cancel opening') or find(its, text='Success!') or None, 60, step=0.5)
    cancel_tapped = cancelled_seen = False
    if got and buttons(ctx.tree(), 'Cancel opening'):
        tap_button(ctx, 'Cancel opening')
        cancel_tapped = True
        cancelled_seen = bool(ctx.wait_for(lambda its: find(its, text=CANCELLED), 30))
    time.sleep(10)
    reads = [{'cancel_tapped': cancel_tapped, 'cancelled_seen': cancelled_seen, 'spent': spent(snapshot),
              'funding_seen': funding_seen(f_txid)}]
    texts = [it.get('text') for it in ctx.tree() if it.get('text') and len(it.get('text')) > 12][-4:]
    for label in ('Ok', 'Close'):
        if buttons(ctx.tree(), label):
            tap_button(ctx, label)
            break
    ctx.dev.shell(f'mv {MOVED}/* {places.DOWNLOAD}/', check=False)
    back = sorted(places.downloads(ctx))
    ctx.boot()                                            # E12: the restart's scan would send a mark the cancel kept
    bolt11 = away.create_ln_request(ctx, PAY_SAT)
    away.back_home(ctx)
    r = st.b.lnpay(bolt11, timeout=60)
    if not r.get('success'):
        raise HarnessError(f'S11: B could not pay the request (the stimulus of the round): {r.get("log", [])[-1:]}')
    st.b.settled()
    time.sleep(10)
    reads.append(dict(reads[0], spent=spent(snapshot), funding_seen=funding_seen(f_txid)))
    verdicts = [safety.judge_held_opening(r) for r in reads]
    ok = all(v[0] for v in verdicts)
    msg = '' if ok else '; '.join(f'read {n + 1}: {v[1]}' for n, v in enumerate(verdicts) if not v[0])
    c = Check('s11.mempool.empty', ok, msg)
    if not ok:
        c.evidence = ctx.save_evidence('s11-refusal', screenshot=False)
    checks.insert(0, c)
    log = '\n'.join(ctx.dev.app_log(ctx.dev.pid() or 0))
    checks += [Check('s11.refusal.window', True, f'texts after the cancel: {texts}', diagnostic=True),
               Check('s11.refusal.files_back', sorted(names) == back, f'{len(back)} of {len(names)} file(s) back',
                     diagnostic=True),
               Check('s11.round_after_restart', 'written and read back' in log,
                     f'{log.count("written and read back")} «written and read back» line(s) since the restart',
                     diagnostic=True)]
    mine(3)
    return checks
