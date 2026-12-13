"""S14 open-gate-backup-failed-cancel (inventory §4 В, P1, row open-gate-backup-failed-cancel; BR-259; BR-538): the
backup cannot be written — the opening is held, the window says so, and «Cancel opening» moves no funds.

Stand Ф1 + the top-up. A written file place (none → one made on the page as in S10); a block for a mempool an earlier run
left; every file of Download moved out (the inventory says `rm`; a move is the same «document gone» for the provider and
lets the file come back for the scenarios after this one); the opening of 1 000 000 sat to B (S11's steps); W1's unspent
outpoints read (bitcoind's `w1watch`) right before «Yes»; «Yes». The held opening is produced (B lists its channel, else a
harness error). The window polled (≤ 45 s, the funding txid looked up in bitcoind at every poll) until «Backup not saved»
with its buttons, 3 s more, and 20 s in all (BR-454 note (1): longer than the gate's own timer of 15 s — a gate that would
still send, at once or by its timer, gets the time to, before the tap); «Cancel opening» → «Opening cancelled. Your funds
have not moved.»; 10 s; read. Then Ok, the files moved back, the app restarted (S11's E12: the place is written again only
by a new process), mine 3.
Named check: s14.funds_not_moved ← fault s14-failed-place-written [py] (QEChannelGate._evaluate: a finished round counts
as «written» whatever its places answered — the inventory's `_evaluate` fault), s14-timeout-sends [py]
(QEChannelGate._on_timeout: the gate's timer sends the opening) — the window: «Backup not saved», the line
«The opening transaction has not been sent yet: your funds have not moved.», the buttons Retry / Save manually / Cancel
opening; the funding never seen in bitcoind while the window was polled; «Cancel opening» tapped and «Opening cancelled»
shown; after it every snapshot outpoint unspent (`gettxout`, the mempool included), the funding neither in the mempool
nor in the chain, B's channel not OPEN (safety.judge_failed_cancel).
Diagnostics: the seconds from the held channel at B (right after «Yes») to the window (the inventory's «≤ 15 s»: a
duration, recorded, never asserted); the window's lines; the files back.
"""
import time

from emutest import places, safety
from emutest.device import find
from emutest.runner import Check

ID = 'S14'
TITLE = 'open-gate-backup-failed-cancel'
FAULTS = {'s14-failed-place-written': 's14.funds_not_moved', 's14-timeout-sends': 's14.funds_not_moved'}
HOLD_S = 20          # the gate's timer (qechannelgate.py GATE_WAIT) is 15 s
STIMULI = ()
OPEN_SAT = 1_000_000
MOVED = '/data/local/tmp/s14-places'


def run(ctx):
    st = ctx.stand
    ctx.ensure_home()
    ctx.ln_gate()
    h = places.hold_opening(ctx, OPEN_SAT, MOVED)
    w = places.wait_failed_window(ctx, h['txid'], hold=HOLD_S)
    read = {'window': w['window'], 'ever': w['ever'], 'cancel_tapped': False, 'cancelled_seen': False}
    if places.buttons(ctx.tree(), 'Cancel opening'):
        places.tap_gate_button(ctx, 'Cancel opening')
        read['cancel_tapped'] = True
        read['cancelled_seen'] = bool(ctx.wait_for(lambda its: find(its, text=safety.CANCELLED), 30))
    time.sleep(10)
    read.update(spent=safety.spent(h['snapshot']), funding_seen=safety.funding_seen(h['txid']),
                b_state=safety.b_state(st, h['point']))
    ok, msg = safety.judge_failed_cancel(read)
    c = Check('s14.funds_not_moved', ok, msg)
    if not ok:
        c.evidence = ctx.save_evidence('s14-refusal', screenshot=False)
    places.close_window(ctx)
    back = places.move_back(ctx, MOVED)
    ctx.boot()
    safety.mine(3)
    return [c,
            Check('s14.window.seconds', True, f'{w["seconds"]} s from «Yes» to the window; lines {w["window"]["lines"]}; '
                  f'B\'s channel {h["point"]} {read["b_state"]}; {h["mined"]} tx(s) left in the mempool mined',
                  diagnostic=True),
            Check('s14.files_back', back == h['names'], f'{len(back)} of {len(h["names"])} file(s) back',
                  diagnostic=True)]
