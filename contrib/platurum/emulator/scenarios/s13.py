"""S13 open-blocked-until-place (inventory §4 В, P1, row open-blocked-until-place; BR-259; BR-538): Connect and «Open
Channel...» stay locked until a place of the channel backup is chosen; once one is chosen in the badge's sheet, the same
opening goes out.

Stand Ф1 + the top-up. Every place unticked on the page and Download emptied (places.clear, as S10); a block for a mempool
an earlier run left; a snapshot of W1's unspent outpoints (bitcoind's `w1watch`). Channels → Open Channel; the badge's
line read; `<B>@10.0.2.2:9735` typed and read back (S11's typing) and 1 000 000 sat — so a place is the only thing
missing; the `enabled` of «Connect» and «Open Channel...» read from the probe; both pressed anyway; 5 s.
Then the badge → its sheet «Where to keep the channel backup» → «A file you choose» → DocumentsUI → Download → SAVE →
«Yes, it is copied» → «Done» (the inventory's way is «Share manually»; a file is taken so that the scenarios after this
one find a written file place, the gate's ordinary path — the report says so). «Connect» read and pressed → «Connected
to …»; «Open Channel...» read and pressed → «Open Channel» → «Open Lightning channel?» Yes → B's new channel; its funding
txid looked up in bitcoind within 60 s; «Success!» → Ok; mine 3.
Named check: s13.blocked ← fault s13-buttons-unlocked [qml] (OpenChannelDialog's `_placeChosen` always true: both
buttons enabled with no place) — the badge's line is the inventory's text; before the place both buttons disabled, no
«Connected to …», B gained no channel, W1's outpoints unspent, the app log gained no «opening channel» line; after the
place both enabled, B gained exactly one channel, its funding in bitcoind's mempool or chain, and the log gained that line
(so the log is read, not blind) (safety.judge_blocked). The inventory's fault (`_place_chosen()` → True in
QEChannelOpener) is not this scenario's: the QML lock keeps both buttons disabled over it (the report, P1).
Diagnostics: places unticked at the start, the sheet's new file, «Success!».
"""
import time

from emutest import places, safety
from emutest.device import HarnessError, find
from emutest.runner import Check
from emutest.stand import rpc

ID = 'S13'
TITLE = 'open-blocked-until-place'
FAULTS = {'s13-buttons-unlocked': 's13.blocked'}
STIMULI = ()
OPEN_SAT = 1_000_000


def connected_line(its) -> bool:
    return any((it.get('text') or '').startswith('Connected to') for it in its)


def opening_lines(ctx) -> int:
    return sum('opening channel' in l for l in ctx.dev.app_log(ctx.dev.pid() or 0))


def run(ctx):
    st = ctx.stand
    ctx.ensure_home()
    ctx.ln_gate()
    unticked = places.clear(ctx)
    left = safety.quiet_mempool()
    snapshot = st.w1_unspent()
    known = safety.b_points(st)
    connect = f'{st.f1["b_node"]}@10.0.2.2:{st.f1["b_ln_port"]}'
    log0 = opening_lines(ctx)
    places.open_window(ctx)
    its = ctx.tree()
    line = [its[i].get('text') for i in find(its, name='channelBackupBadgeLine')]
    places.type_connect(ctx, connect)
    places.type_amount(ctx, OPEN_SAT)
    its = ctx.tree()
    read = {'badge_line': line[0] if line else None, 'connect': places.button_states(its, 'Connect'),
            'open': places.button_states(its, 'Open Channel...')}
    for label in ('Connect', 'Open Channel...'):
        idx = [i for i in find(its, text=label) if 'Button' in its[i].get('class', '')]
        if idx:
            ctx.tap_item(its[idx[-1]])
            time.sleep(1)
    time.sleep(5)
    its = ctx.tree()
    read.update(connected_line=connected_line(its), b_new=sorted(safety.b_points(st) - known),
                spent=safety.spent(snapshot))
    log1 = opening_lines(ctx)
    # the place, chosen where the window sends the person: the badge → its sheet
    badge = find(its, name='channelBackupBadge')
    if not badge:
        raise HarnessError('S13: no badge in the opening window')
    ctx.tap_item(its[badge[0]])
    name = places.add_file_in_sheet(ctx)
    time.sleep(2)
    after = {'connect': places.button_states(ctx.tree(), 'Connect')}
    if after['connect'] == [True]:
        places.connect(ctx)
    time.sleep(1)
    after['open'] = places.button_states(ctx.tree(), 'Open Channel...')
    b_new, funding, success = [], None, False
    if after['open'] == [True]:
        places.to_confirm(ctx)
        places.tap_button(ctx, 'Yes')
        t0 = time.time()
        while time.time() - t0 < 60:
            b_new = sorted(safety.b_points(st) - known)
            if len(b_new) == 1:
                funding = safety.funding_seen(b_new[0].split(':')[0])
                if funding:
                    break
            time.sleep(1)
        success = bool(ctx.wait_for(lambda its: find(its, text='Success!'), 60))
    after.update(b_new=b_new, funding=funding)
    read['after'] = after
    read['opening_log'] = (log0, log1, opening_lines(ctx))
    ok, msg = safety.judge_blocked(read)
    c = Check('s13.blocked', ok, msg)
    if not ok:
        c.evidence = ctx.save_evidence('s13-blocked', screenshot=False)
    checks = [c,
              Check('s13.setup', True, f'{unticked} place(s) unticked; {left} tx(s) left in the mempool mined; '
                    f'the sheet made «{name}»; «Success!» {"shown" if success else "not shown"}', diagnostic=True)]
    if success:
        places.tap_button(ctx, 'Ok')
    safety.mine(3)
    return checks
