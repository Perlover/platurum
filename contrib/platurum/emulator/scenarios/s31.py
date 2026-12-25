"""S31 behind-no-local-force-close (inventory §4 В, P1, row behind-no-local-force-close; BR-328, BR-334; BR-732, track
emu-close): the wallet file went back to an older one, so the wallet's own commitment is revoked: publishing it would cost the
whole channel. The backup place holds the newer state; the wallet says so and does not close the channel by itself.

Stand Ф6: one Ci per run. The wallet file kept aside with the app stopped; PAYMENTS payments of Ci to the app, each a state
further, the place's record read at Ci's ctn; Ci silent (closing.silence); the older file put back, the app started. While Ci is
silent: the Channels tab's backup row, the close window, a finger on «Local Force-close» — and, if the row took it, the
closing gone through to its end, so that a lost guard shows its price in bitcoind; then a NEW place, read by the pinned
decoder. Then the diagnostic tail (≤ TAIL_S): «Request Force-close» → Yes, Ci back.
Named checks:
  s31.no_local  ← fault s31-mark-not-read [py] (Channel.is_behind reads no mark): the row says the place «holds a newer state
                  of the channel with …»; «Local Force-close» is there, off, and not chosen after the press; bitcoind — the
                  funding is unspent then, and at the end of the run not spent by the wallet's revoked commitment, whoever
                  closed (closing.judge_no_local_close);
  s31.place     ← fault s31-stale-as-clean [py] (state_backup_record without `not behind and`): the new place's record of the
                  channel is `stale` at the wallet's older ctn, every other open channel's `clean` (closing.judge_stale).
Diagnostics: s31.request — who sent channel_reestablish first and whether the node proved the wallet behind, whose commitment
spent the funding, how many sat of the wallet's part came to W1. NOT judged: when the wallet's message comes first an Electrum
node closes without its proof, and the wallet does not find its part (BR-329, measured 25.12.2026); when Ci's comes
first its proof is lost at a restart (BR-736) and the request waits for a new connection (BR-737). It becomes a named
check once they are cured. s31.card (the row's texts and the seconds), s31.states (the ctns). A channel the tail left open is closed
by Ci at the end, so that no later run takes it.
"""
import time

from emutest import away, closing, places, restore
from emutest.device import HarnessError
from emutest.runner import Check

ID = 'S31'
TITLE = 'behind-no-local-force-close'
FAULTS = {'s31-mark-not-read': 's31.no_local', 's31-stale-as-clean': 's31.place'}
STIMULI = ()
PAYMENTS = 2
PAY_SAT = 1000
CARD_S = 90
TAIL_S = 90


def make_behind(ctx, e, peer, name: str) -> dict:
    """the older wallet file in place, the place file and Ci PAYMENTS payments further, Ci silent; the app on Home"""
    old = closing.keep_wallet_file(ctx)
    ctx.boot()
    e, peer, s0 = closing.next_ci(ctx, ID)
    for _ in range(PAYMENTS):
        bolt11 = away.create_ln_request(ctx, PAY_SAT)
        away.back_home(ctx)
        r = peer.lnpay(bolt11, timeout=60)
        if not r.get('success'):
            raise HarnessError(f'S31: C{e["i"]} could not pay the app: {r.get("log", [])[-1:]}')
    s = peer.settled()
    if s['remote_ctn'] <= s0['remote_ctn']:
        raise HarnessError(f'S31: C{e["i"]}\'s ctn did not move ({s0["remote_ctn"]} → {s["remote_ctn"]})')
    got = closing.wait_record(ctx, name, e['channel_id'], (s['remote_ctn'], 'clean'))
    if got != (s['remote_ctn'], 'clean'):
        raise HarnessError(f'S31: the place holds {got}, C{e["i"]} is at ctn {s["remote_ctn"]}: nothing to be behind of')
    want = closing.commitment(peer, e['channel_point'])
    closing.silence(peer, e['port'])
    closing.put_wallet_file_back(ctx, old)
    ctx.boot()
    return {'ctn_old': s0['remote_ctn'], 'ctn_new': s['remote_ctn'], 'peer_sat': int(s['local_balance']), 'want': want,
            'scid': s['short_channel_id']}


def try_local(ctx, e, revoked: str) -> dict:
    """the row on the Channels tab, the close window, a finger on «Local Force-close»; a row that took it is gone through"""
    places.nav(ctx, 'Channels')
    t0, card = time.time(), []
    while time.time() - t0 < CARD_S:
        card = places.state_row(ctx.tree())['lines']
        if any(closing.AHEAD in (t or '') for t in card):
            break
        time.sleep(1)
    seconds = round(time.time() - t0, 1)
    closing.open_close_window(ctx, e)
    before = closing.methods(ctx.tree())
    closing.press_method(ctx, closing.LOCAL)
    after = closing.methods(ctx.tree())
    if after.get(closing.LOCAL, (None, None))[1]:
        places.tap_button(ctx, closing.CLOSE)
        closing.leave_save_window(ctx)
        closing.answer_yes(ctx)
        c = closing.wait_closing(e['channel_point'], 30)
        closing.close_message(ctx)
    else:
        time.sleep(3)
        c = closing.closing(e['channel_point'])
        away.back_home(ctx, tries=6)
    return {'card': card, 'before': before, 'after': after, 'closing': c, 'revoked': revoked, 'seconds': seconds}


def tail(ctx, e, peer, b: dict) -> str:
    """the diagnostic end, TAIL_S in all: «Request Force-close», Ci back; who sent channel_reestablish first and whether Ci
    proved the wallet behind (the app's log), whose commitment spent the funding, how much of the wallet's part came to W1.
    Nothing here turns the scenario red (BR-329)"""
    closing.open_close_window(ctx, e)
    closing.press_method(ctx, closing.REQUEST)
    places.tap_button(ctx, closing.CLOSE)
    closing.answer_yes(ctx)
    told = closing.message(ctx, 'Request sent', 30)
    closing.close_message(ctx)
    sizes = ctx.dev.app_log_sizes()
    t0 = time.time()
    closing.wake(peer, e['port'])
    c = closing.wait_closing(e['channel_point'], TAIL_S)
    spent_s, part, back = round(time.time() - t0), None, None
    if c is not None and c['txid'] == b['want']:
        restore.mine(1)
        out = closing.paid_part(c, b['peer_sat'])
        part = next((o['sat'] for o in c['outs'] if out == f'{c["txid"]}:{o["n"]}'), None)
        while out and restore.spender(out) is None and time.time() - t0 < TAIL_S:
            time.sleep(2)
        if out:
            restore.mine(1)
            r = restore.sweep_read(out)
            back = bool(r['spender']) and all(mine for _a, mine in r['outputs_ismine'])
    order = closing.reestablish_order(ctx.dev.app_log_since(sizes), b['scid'])
    whose = 'nobody\'s' if c is None else 'the node\'s' if c['txid'] == b['want'] else f'{c["txid"]}'
    return (f'«{told}»; channel_reestablish first from the {order["first"]}, the node\'s proof: {order["proved"]}; the funding '
            f'spent by {whose} commitment after {spent_s} s; the wallet\'s part: {part} sat, came to W1: {back}')


def run(ctx):
    ctx.ensure_home()
    e, peer, s = closing.next_ci(ctx, ID)
    name = closing.fresh_place(ctx, e['channel_id'], s['remote_ctn'])
    revoked, _csv = closing.own_commitment(ctx, name, e['channel_id'])
    checks = []
    try:
        b = make_behind(ctx, e, peer, name)
        local = try_local(ctx, e, revoked)
        shown = ctx.save_evidence('s31-local') if local['after'].get(closing.LOCAL) != (False, False) else None
        checks.append(Check('s31.card', True, f'{local["card"]} after {local["seconds"]} s', diagnostic=True))
        checks.append(Check('s31.states', True, f'C{e["i"]} at {e["channel_point"]}: the wallet at ctn {b["ctn_old"]}, the '
                                                f'place and the node at {b["ctn_new"]}', diagnostic=True))
        added = closing.new_place(ctx)
        closing.wait_record(ctx, added, e['channel_id'])
        ok, msg = closing.judge_stale(closing.records(ctx, added), e['channel_id'], b['ctn_old'],
                                      [n['cid'] for n in closing.open_nodes(ctx.stand, but=e['i'])])
        checks.append(Check('s31.place', ok, msg))
        if local['closing'] is None:
            try:
                said = tail(ctx, e, peer, b)
            except HarnessError as x:               # a step of the diagnostic tail that failed is its answer, no more
                said = f'not measured: {x}'
            checks.append(Check('s31.request', True, said, diagnostic=True))
    except HarnessError as x:
        x.checks = checks                           # what was judged before it stays in the verdict
        raise
    finally:
        closing.wake_if_silent(peer, e['port'])
    local['at_end'] = restore.spender(e['channel_point'])
    ok, msg = closing.judge_no_local_close(local)
    checks.insert(0, Check('s31.no_local', ok, msg))
    checks[0].evidence = shown
    closing.finish(peer, e['channel_point'])
    closing.settle_home(ctx)
    return checks
