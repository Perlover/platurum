"""S16 open-gate-held-after-restart (inventory §4 В, P1, row open-gate-held-after-restart; BR-259 plan v2 Р7, Р8, Р13;
BR-538): an opening held when the app died is a row of the Channels tab after the next start, and «Cancel opening» there
moves no funds.

Stand Ф1 + the top-up. The held opening of S14 (a written place, the files of Download moved out, 1 000 000 sat to B, W1's
outpoints read right before «Yes», the held channel produced at B) up to «Backup not saved»; 3 s; `am force-stop` and a
start (ctx.boot: the files stay out, so the restart's round fails too and nothing may be sent by itself). Channels:
the state row polled ≤ 90 s (the gate scans only once the wallet is synchronised) — its title and buttons; «Cancel opening»
on the row → the row gone (≤ 30 s); 10 s; read. Then the files moved back, the app restarted, mine 3.
Named check: s16.row_after_restart ← fault s16-scan-skips-marked [py] (QEChannelGate._scan skips every marked channel —
the inventory's fault) — the row «The channel with … is waiting for its backup» with «Cancel opening»; the row
gone after the tap; the funding txid neither in the mempool nor in the chain, every snapshot outpoint unspent
(`gettxout`) (safety.judge_held_row). A failed end of the opening is an ERROR of the app's log: the detectors read the
logs of every process of the scenario, this middle one too (BR-553 D7).
Own fault (brief, cell rule 6): s16-restart-cancel-sends [py] (QEChannelGate._finish_restart: the row's «Cancel opening»
sends the funding instead) — the same check.
Diagnostics: the row as read; the files back; the dot of the Channels tab (an M3Badge over the tab's label, read on Home:
opening the tab clears it) — the place's own failure raises it too (README, G6), so it cannot tell the gate; the card
about pausing the app does not (the stand's config counts it as seen).
"""
import time

from emutest import places, safety
from emutest.device import HarnessError, find
from emutest.runner import Check

ID = 'S16'
TITLE = 'open-gate-held-after-restart'
FAULTS = {'s16-scan-skips-marked': 's16.row_after_restart', 's16-restart-cancel-sends': 's16.row_after_restart'}
STIMULI = ()
OPEN_SAT = 1_000_000
MOVED = '/data/local/tmp/s16-places'


def channels_dot(its) -> bool:
    """an M3Badge drawn over the Channels label of the navigation bar (its centre within the label's column)"""
    label = [its[i] for i in find(its, name='navigationLabel') if its[i].get('text') == 'Channels']
    if not label:
        raise HarnessError('S16: no «Channels» in the navigation bar')
    lx, ly, lw, lh = label[-1]['rect']
    mid = lx + lw / 2
    for it in its:
        if 'M3Badge' not in it.get('class', '') or it.get('opacity', 1) <= 0.01:
            continue
        x, y, w, h = it['rect']
        if abs(x + w / 2 - mid) < 48 and ly - 80 < y < ly:
            return True
    return False


def run(ctx):
    st = ctx.stand
    ctx.ensure_home()
    ctx.ln_gate()
    h = places.hold_opening(ctx, OPEN_SAT, MOVED)
    w = places.wait_failed_window(ctx, h['txid'])
    if not w['window']['title']:
        raise HarnessError(f'S16: no «{safety.FAILED_TITLE}» after the opening (window {w["window"]})')
    time.sleep(3)
    ctx.boot()                                       # am force-stop + a start; W1 unlocked
    dot = channels_dot(ctx.tree())
    places.nav(ctx, 'Channels')
    row = ctx.wait_for(lambda its: (lambda r: r if r['title'] and safety.ROW_TITLE.match(r['title']) else None)(
        places.state_row(its)), 90, step=1.0) or places.state_row(ctx.tree())
    read = {'title': row['title'], 'buttons': row['buttons'], 'cancel_tapped': False, 'row_gone': False}
    if row['title'] and 'Cancel opening' in row['buttons']:
        places.tap_gate_button(ctx, 'Cancel opening', name='channelBackupStateButton')
        read['cancel_tapped'] = True
        read['row_gone'] = bool(ctx.wait_for(
            lambda its: not safety.ROW_TITLE.match(places.state_row(its)['title'] or ''), 30))
    time.sleep(10)
    read.update(spent=safety.spent(h['snapshot']), funding_seen=safety.funding_seen(h['txid']))
    ok, msg = safety.judge_held_row(read)
    c = Check('s16.row_after_restart', ok, msg)
    if not ok:
        c.evidence = ctx.save_evidence('s16-row', screenshot=False)
    back = places.move_back(ctx, MOVED)
    ctx.boot()
    safety.mine(3)
    return [c,
            Check('s16.dot', dot, f'the Channels tab {"has" if dot else "has no"} dot', diagnostic=True),
            Check('s16.row', True, f'row {row}; {h["mined"]} tx(s) left in the mempool mined',
                  diagnostic=True),
            Check('s16.files_back', back == h['names'], f'{len(back)} of {len(h["names"])} file(s) back',
                  diagnostic=True)]
