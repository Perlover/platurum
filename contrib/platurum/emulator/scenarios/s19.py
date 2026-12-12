"""S19 incoming-allowed-after-connect (inventory §4 В, P1, row incoming-allowed-after-connect; BR-52, BR-78, BR-151, BR-259
Р-О; BR-553): a node the person pressed Connect on may open one channel to the wallet; the backup holds it, and the person
is told, the app being away.

Stand Ф1; B is paid coins by the miner (safety.fund_b: the stand gives it none). A written file place. Channels → Open
Channel → B's connect string typed → Connect → «Connected to …»; B lists W1 among its peers (else a harness error: the
stimulus is alive); the device's clock; HOME; at once — Android freezes the process some 10 s later — B opens a channel of
0.02 BTC to W1's node. Read while the app is away: the shade (≤ 30 s), the place file. Three blocks; the app opened again
(the accepted channel spent the allowance, so the app's next tick away closed the connection: OPEN cannot come before);
B's new channel (≤ 120 s).
Named check: s19.incoming ← fault s19-no-allowance [py] (QEChannelOpener.connectPeer gives no allowance — the inventory's
fault: the core refuses, and logs the refusal, the fault's `expect_log`) — B's open_channel accepted; before the return
one notification id 1 with the inventory's text, posted after the clock, and the new channel in the place file (the decoder
pinned to v1.0.3); after it B lists exactly one new channel, OPEN (safety.judge_incoming). The app's refusal is the check's
red, with B's words; it is no harness error.
Diagnostics: the new channel in the tab's list; the notification gone once the Channels tab is opened.
It leaves B money outside the stand's channel: no scenario in which B pays may follow in the session (sessions.txt,
peer.refuse_money_elsewhere).
"""
import time

from emutest import away, places, safety
from emutest.device import find
from emutest.runner import Check

ID = 'S19'
TITLE = 'incoming-allowed-after-connect'
FAULTS = {'s19-no-allowance': 's19.incoming'}
STIMULI = ()
OPEN_S = 120


def run(ctx):
    st = ctx.stand
    ctx.ensure_home()
    ctx.ln_gate()
    safety.fund_b(st, places.B_COINS_SAT)
    places.ensure_place(ctx)
    name = places.place_files(ctx)[0]
    read = places.incoming(ctx, places.connect_and_leave(ctx))
    ids = []
    t0 = time.time()
    while read['channel_id'] and time.time() - t0 < 10:
        ids = places.read_backup(ctx, name).get('ids') or []
        if read['channel_id'] in ids:
            break
        time.sleep(1)
    read['in_file'] = bool(read['channel_id']) and read['channel_id'] in ids
    safety.mine(3)
    places.reopen(ctx)
    new, t0 = [], time.time()
    while time.time() - t0 < (OPEN_S if not read['error'] else 0.1):
        new = sorted((c['channel_point'], c['state']) for c in st.b.call('list_channels')
                     if c['channel_point'] not in read['known'])
        if [s for _p, s in new] == ['OPEN']:
            break
        time.sleep(2)
    read['b_new'] = new
    ok, msg = safety.judge_incoming(read)
    c = Check('s19.incoming', ok, msg)
    if not ok:
        c.evidence = ctx.save_evidence('s19-incoming', screenshot=False)
    places.nav(ctx, 'Channels')
    time.sleep(3)
    its = ctx.tree()
    rows = len([i for i in find(its, cls='ChannelDelegate')])
    left = [n['id'] for n in away.shade(ctx) if n['id'] == safety.INCOMING_ID]
    places.nav(ctx, 'Wallet')
    return [c, Check('s19.list', rows > 0, f'{rows} channel row(s) on the Channels tab', diagnostic=True),
            Check('s19.note_gone', not left, f'the notification id {safety.INCOMING_ID} after the Channels tab was opened: '
                  f'{"still there" if left else "gone"}', diagnostic=True)]
