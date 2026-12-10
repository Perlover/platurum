"""S15 open-gate-save-manually (inventory §4 В, P1, row open-gate-save-manually; BR-259 plan v2 Р5; BR-538): «Save
manually» of a held opening — the system chooser, the return, «Did you send the backup?»: «No» keeps the opening held,
«Yes» sends it.

Stand Ф1 + the top-up. The held opening of S14 (a written place, the files of Download moved out, 1 000 000 sat to B, W1's
outpoints read right before «Yes», the held channel produced at B) up to «Backup not saved». «Save manually» → the system
chooser over the app (`dumpsys activity activities`: the resumed activity is a ChooserActivity, ≤ 15 s, else a harness
error) → BACK → the question with «Yes, open the channel» / «No» → «No» → 3 s → read 1: the window again «Backup not
saved» with Retry / Save manually / Cancel opening, the funding txid nowhere in bitcoind, W1's outpoints unspent. Only if
read 1 holds: «Save manually» → the chooser → BACK → the question → «Yes, open the channel» → the funding looked up in
bitcoind (≤ 60 s) → read 2. Then the window closed, the files moved back (the share file the app wrote into Download
stays), the app restarted, mine 3.
Named check: s15.no_keeps_held ← fault s15-no-sends [py] (QEChannelGate._act_on_loop: «No» resolves the gate as «Yes» —
the inventory's fault) — the question shown both times; after «No» the window and its three buttons back, the funding
nowhere, every outpoint unspent; after «Yes» the funding in the mempool or the chain (safety.judge_save_manually).
Diagnostics: the chooser's component both times; the files back.
"""
import time

from emutest import places, safety
from emutest.device import HarnessError, find
from emutest.runner import Check

ID = 'S15'
TITLE = 'open-gate-save-manually'
FAULTS = {'s15-no-sends': 's15.no_keeps_held'}
STIMULI = ()
OPEN_SAT = 1_000_000
MOVED = '/data/local/tmp/s15-places'


def chooser_round(ctx) -> dict:
    """«Save manually» → the chooser over the app → BACK → the question; returns {'chooser': its component, 'asked'}"""
    places.tap_gate_button(ctx, 'Save manually')
    comp, t0 = None, time.time()
    while time.time() - t0 < 15:
        dump = ctx.dev.shell('dumpsys activity activities', check=False)
        comp = safety.resumed_activity(dump)
        if comp and 'ChooserActivity' in comp:
            # the lines the parser reads, kept for its cell (fixtures/s15-chooser.dumpsys.txt)
            ctx.measure.setdefault('s15_resumed_lines', [l.strip() for l in dump.split('\n')
                                                         if 'ResumedActivity' in l][:4])
            break
        time.sleep(0.5)
    else:
        raise HarnessError(f'S15: no chooser over the app after «Save manually» (resumed: {comp})')
    time.sleep(1)
    ctx.dev.keyevent('4')
    asked = ctx.wait_for(lambda its: places.gate_window(its)['ask'] and places.gate_window(its)['buttons'] ==
                         [safety.ASK_YES, safety.ASK_NO], 20, step=0.5)
    return {'chooser': comp, 'asked': bool(asked)}


def run(ctx):
    st = ctx.stand
    ctx.ensure_home()
    ctx.ln_gate()
    h = places.hold_opening(ctx, OPEN_SAT, MOVED)
    w = places.wait_failed_window(ctx, h['txid'])
    if not w['window']['title']:
        raise HarnessError(f'S15: no «{safety.FAILED_TITLE}» after the opening (window {w["window"]})')
    first = chooser_round(ctx)
    no = {'asked': first['asked'], 'window': places.gate_window(ctx.tree())}
    if first['asked']:
        places.tap_gate_button(ctx, safety.ASK_NO)
        time.sleep(3)
        no['window'] = places.wait_failed_window(ctx, h['txid'], timeout=15)['window']
    no.update(spent=safety.spent(h['snapshot']), funding_seen=safety.funding_seen(h['txid']))
    yes, second = None, {}
    if not safety.judge_failed_window(no['window']) and not no['funding_seen'] and not no['spent'] and no['asked']:
        second = chooser_round(ctx)
        yes = {'asked': second['asked'], 'funding_seen': None}
        if second['asked']:
            places.tap_gate_button(ctx, safety.ASK_YES)
            t0 = time.time()
            while time.time() - t0 < 60 and not yes['funding_seen']:
                yes['funding_seen'] = safety.funding_seen(h['txid'])
                time.sleep(1)
    ok, msg = safety.judge_save_manually(no, yes)
    c = Check('s15.no_keeps_held', ok, msg)
    if not ok:
        c.evidence = ctx.save_evidence('s15-save-manually', screenshot=False)
    ctx.wait_for(lambda its: find(its, text='Success!') or places.buttons(its, 'Ok') or None, 30)
    places.close_window(ctx)
    back = places.move_back(ctx, MOVED)
    ctx.boot()
    safety.mine(3)
    return [c,
            Check('s15.chooser', True, f'the chooser: {first.get("chooser")}, then {second.get("chooser")}; '
                  f'{h["mined"]} tx(s) left in the mempool mined', diagnostic=True),
            Check('s15.files_back', set(h['names']) <= set(back),
                  f'{len(set(h["names"]) & set(back))} of {len(h["names"])} file(s) back; Download now {len(back)}',
                  diagnostic=True)]
