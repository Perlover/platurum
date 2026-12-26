"""S31 behind-no-local-force-close (inventory §4 В, P1, row behind-no-local-force-close; BR-328, BR-334; BR-732, track
emu-close): the wallet file went back to an older one, so the wallet's own commitment is revoked: publishing it would cost the
whole channel. The backup place holds the newer state; the wallet says so and does not close the channel by itself.

Stand Ф6: one Ci per run. The wallet file kept aside with the app stopped; PAYMENTS payments of Ci to the app, each a state
further, the place's record read at Ci's ctn; Ci silent (closing.silence); the older file put back, the app started. While Ci is
silent: the Channels tab's backup row, the close window, a finger on «Local Force-close» — and, if the row took it, the
closing gone through to its end, so that a lost guard shows its price in bitcoind; then a NEW place, read by the pinned
decoder. Then what the card advises, «Request Force-close» → Yes; the app stopped; Ci back for as long as it takes to close
the channel by force, by itself, and silent again; a block; the app started.
Named checks:
  s31.no_local  ← fault s31-mark-not-read [py] (Channel.is_behind reads no mark): the row says the place «holds a newer state
                  of the channel with …», this channel's node; «Local Force-close» is there, off, and not chosen after the
                  press, «Request Force-close» on; bitcoind — the funding is unspent then, and at the end of the run not spent by
                  the wallet's revoked commitment, whoever closed (closing.judge_no_local_close). Judged at the press and again
                  at the end; a step of the stand that fails in between does not take a red of it away, and one red is final
                  (NO_RETRY);
  s31.place     ← fault s31-stale-as-clean [py] (state_backup_record without `not behind and`): the new place's record of the
                  channel is `stale` at the wallet's older ctn, every other open channel's `clean` (closing.judge_stale);
  s31.returned  ← fault s31-no-sweep [py] (BR-329 undone: nothing is taken from a node's commitment whose point the wallet does
                  not know): bitcoind — the funding is spent by the node's own commitment (its txid read from Ci before), and
                  the wallet's output of it by a confirmed transaction paying only W1, its fee not above the commitment's
                  (closing.judge_returned). The node proved nothing: it and the wallet were never awake together
                  (closing.closes_alone), and the app's log says so (else a harness error).
                  The check's text, green or red: who closed, by whose commitment, how many sat of the wallet's part came to W1.
Diagnostics: s31.request — the words after «Request Force-close»;
s31.card (the row's texts and the seconds), s31.states (the ctns); s31.stand — a step that failed after the loss.
**What S31 does not see:** the request reaching the node. When both come back it is a race whose channel_reestablish is first:
the node's own proves the wallet behind, and then the request waits for a new connection (BR-737); until that is cured no named
check can stand on it. Every fault is proven in a session of its own (`prove ONLY=S31:<fault>`): each run spends one of the
stand's five channels.
"""
import time

from emutest import away, closing, places, restore
from emutest.device import HarnessError
from emutest.runner import Check

ID = 'S31'
TITLE = 'behind-no-local-force-close'
FAULTS = {'s31-mark-not-read': 's31.no_local', 's31-stale-as-clean': 's31.place', 's31-no-sweep': 's31.returned'}
STIMULI = ()
NO_RETRY = ('s31.no_local',)         # one revoked commitment out, or one open way to it, is the defect
PAYMENTS = 2
PAY_SAT = 1000
CARD_S = 90
SWEEP_S = 120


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


def try_local(ctx, e, read: dict):
    """the row on the Channels tab, the close window, a finger on «Local Force-close»; a row that took it is gone through.
    Fills `read` for closing.judge_no_local_close; 'after' last, so that `read` is whole once it is there"""
    places.nav(ctx, 'Channels')
    t0, card = time.time(), []
    while time.time() - t0 < CARD_S:
        card = places.state_row(ctx.tree())['lines']
        if any(closing.AHEAD in (t or '') for t in card):
            break
        time.sleep(1)
    seconds = round(time.time() - t0, 1)
    closing.open_close_window(ctx, e)
    read.update(node=e['node'], card=card, seconds=seconds, before=closing.methods(ctx.tree()))
    closing.press_method(ctx, closing.LOCAL)
    after = closing.methods(ctx.tree())
    if after.get(closing.LOCAL, (None, None))[1]:
        places.tap_button(ctx, closing.CLOSE)
        closing.leave_save_window(ctx)
        closing.answer_yes(ctx)
        read['closing'] = closing.wait_closing(e['channel_point'], 30)
        read['after'] = after
        closing.close_message(ctx)
    else:
        time.sleep(3)
        read['closing'] = closing.closing(e['channel_point'])
        read['after'] = after
        away.back_home(ctx, tries=6)


def request(ctx, e) -> str:
    """what the card advises, the node silent: «Request Force-close» → Yes; the words after it"""
    closing.open_close_window(ctx, e)
    closing.press_method(ctx, closing.REQUEST)
    places.tap_button(ctx, closing.CLOSE)
    closing.answer_yes(ctx)
    told = closing.message(ctx, 'Request sent', 30)
    closing.close_message(ctx)
    return told


def closed_without_proof(ctx, e, peer, b: dict) -> Check:
    """the app stopped, the node closes by itself, a block, the app started; the wallet's part awaited: the check s31.returned.
    Green or red, it says what bitcoind holds: who closed, by whose commitment, how much came back"""
    sizes = ctx.dev.app_log_sizes()
    ctx.dev.stop_all()
    c = closing.closes_alone(ctx, peer, e['port'], e['channel_point'])
    restore.mine(1)
    ctx.boot()
    out = closing.paid_part(c, b['peer_sat']) if c['txid'] == b['want'] else None
    sweep = closing.wait_swept(out, SWEEP_S) if out else None
    if closing.reestablish_order(ctx.dev.app_log_since(sizes), b['scid'])['proved']:
        raise HarnessError(f'S31: C{e["i"]} proved the wallet behind: this is no close without a proof')
    read = {'closing': c, 'want': b['want'], 'sweep': sweep, 'capacity': e['capacity']}
    ok, msg = closing.judge_returned(read, 'the node\'s')
    check = Check('s31.returned', ok, '; '.join(x for x in (msg, what_came(read)) if x))
    if not ok:
        check.evidence = ctx.save_evidence('s31-returned', screenshot=False)
    return check


def what_came(read: dict) -> str:
    c, s = read['closing'], read['sweep']
    whose = 'the node\'s own' if c['txid'] == read['want'] else 'not the node\'s'
    said = f'closed by the node alone, the app stopped: the funding is spent by {c["txid"]}, {whose} commitment'
    if s is None or s['spender'] is None:
        return said + '; nothing of the wallet\'s part came to W1'
    part, back, _most = closing.came_back(read)
    return said + f'; of the wallet\'s part of {part} sat {back} came to W1 by {s["spender"]["txid"]}'


def judge_local(e, read: dict) -> Check:
    """s31.no_local by what bitcoind holds now; of a press that was not read whole, the loss alone"""
    read['at_end'] = restore.spender(e['channel_point'])
    judge = closing.judge_no_local_close(read) if read['after'] is not None else \
        closing.judge_not_lost(read['at_end'], read['revoked'])
    check = Check('s31.no_local', *judge)
    check.evidence = read['evidence']
    return check


def leave_none_behind(ctx, e, peer):
    """after a step that failed: Ci awake, and the channel closed by it — the wallet may be behind on it, and no later run may take
    such a channel. What fails here is written down, never told in the place of the first failure"""
    try:
        closing.wake_if_silent(peer, e['port'])
        closing.finish(peer, e['channel_point'])
    except Exception as x:
        ctx.measure.setdefault('s31_left_open', []).append(f'C{e["i"]}: {type(x).__name__}: {x}')


def run(ctx):
    ctx.ensure_home()
    e, peer, s = closing.next_ci(ctx, ID)
    name = closing.fresh_place(ctx, e['channel_id'], s['remote_ctn'])
    revoked, _csv = closing.own_commitment(ctx, name, e['channel_id'])
    checks = []
    local = {'after': None, 'closing': None, 'revoked': revoked, 'evidence': None}
    try:
        b = make_behind(ctx, e, peer, name)
        try_local(ctx, e, local)
        if not judge_local(e, local).ok:
            local['evidence'] = ctx.save_evidence('s31-local')
        checks.append(Check('s31.card', True, f'{local["card"]} after {local["seconds"]} s', diagnostic=True))
        checks.append(Check('s31.states', True, f'C{e["i"]} at {e["channel_point"]}: the wallet at ctn {b["ctn_old"]}, the '
                                                f'place and the node at {b["ctn_new"]}', diagnostic=True))
        added = closing.new_place(ctx)
        closing.wait_record(ctx, added, e['channel_id'])
        ok, msg = closing.judge_stale(closing.records(ctx, added), e['channel_id'], b['ctn_old'],
                                      [n['cid'] for n in closing.open_nodes(ctx.stand, but=e['i'])])
        checks.append(Check('s31.place', ok, msg))
        if local['closing'] is None:
            told = request(ctx, e)
            checks.append(Check('s31.request', told == 'Request sent', f'the words after «Request Force-close»: {told!r}', diagnostic=True))
            checks.append(closed_without_proof(ctx, e, peer, b))
        else:
            checks.append(Check('s31.returned', False, 'not reached: the press closed the channel', kind='missing'))
        closing.wake_if_silent(peer, e['port'])
        checks.insert(0, judge_local(e, local))
        closing.finish(peer, e['channel_point'])
        closing.settle_home(ctx)
    except Exception as x:
        lost = checks[0] if checks and checks[0].id == 's31.no_local' else judge_local(e, local)
        rest = [c for c in checks if c is not lost]
        leave_none_behind(ctx, e, peer)
        if not lost.ok:                         # the loss is the outcome of the run, whatever failed after it
            return [lost] + rest + [Check('s31.stand', False, f'a later step failed: {type(x).__name__}: {x}', diagnostic=True)]
        x.checks = ([lost] if local['after'] is not None else []) + rest
        raise
    return checks
