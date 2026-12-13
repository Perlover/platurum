"""S19 incoming-allowed-after-connect (inventory §4 В, P1, row incoming-allowed-after-connect; BR-52, BR-78, BR-151, BR-259
Р-О; BR-553): a node the person pressed Connect on may open one channel to the wallet; the backup holds it, and the person
is told, the app being away.

Stand Ф1; B is paid coins by the miner (safety.fund_b: the stand gives it none). A written file place. Channels → Open
Channel → B's connect string typed → Connect → «Connected to …»; B lists W1 among its peers (else a harness error: the
stimulus is alive); the device's clock; HOME; Android resumes another package's activity (≤ AWAY_S, else a harness error:
the app was not left), and 1 s more: the app tells «away» by Qt's application state, which follows the activity's pause
(review B finding 5: B opened within a tenth of a second of HOME, a race the app won); then, long before the process is
frozen (some 10 s after it is left, qeawaypeers.py; not measured here), B opens a channel of 0.02 BTC to W1's node. Read
while the app is away: the shade (≤ 30 s), the place file. Three blocks; the app opened again (the accepted channel spent
the allowance, so the app's next tick away closed the connection: OPEN cannot come before); B's new channel (≤ 120 s).
Named check: s19.incoming ← fault s19-no-allowance [py] (QEChannelOpener.connectPeer gives no allowance — the inventory's
fault: the core refuses, and logs the refusal, the fault's `expect_log`) — B's open_channel accepted; before the return
one notification id 1 with the inventory's text, posted after the clock, and the new channel in the place file (the decoder
pinned to v1.0.3); after it B lists exactly one new channel, OPEN (safety.judge_incoming). The app's refusal is the check's
red, with B's words; it is no harness error.
Diagnostics: the new channel in the tab's list; the notification gone once the Channels tab is opened; what Android
resumed after HOME and after how many reads and seconds (a duration, recorded, never asserted).
It leaves B money outside the stand's channel: no scenario in which B pays may follow in the session (sessions.txt,
peer.refuse_money_elsewhere).
"""
import time

from emutest import away, places, safety
from emutest.device import PKG, HarnessError, find
from emutest.runner import Check

ID = 'S19'
TITLE = 'incoming-allowed-after-connect'
FAULTS = {'s19-no-allowance': 's19.incoming'}
STIMULI = ()
OPEN_S = 120
AWAY_S = 10


def wait_away(ctx):
    """after HOME: `dumpsys activity activities` read until the resumed activity is another package's (≤ AWAY_S, else a
    harness error), then 1 s more. Returns (that activity, how many reads, the seconds since the first read). The same
    function stands in s20.py: a proof hashes its own scenario's file, never another's"""
    t0, reads = time.time(), 0
    while True:
        reads += 1
        resumed = safety.resumed_activity(ctx.dev.shell('dumpsys activity activities', check=False))
        if resumed and not resumed.startswith(PKG + '/'):
            seconds = round(time.time() - t0, 1)
            time.sleep(1)
            return resumed, reads, seconds
        if time.time() - t0 > AWAY_S:
            raise HarnessError(f'{ID}: the app is not left {AWAY_S} s after HOME (resumed: {resumed})')
        time.sleep(0.5)


def run(ctx):
    st = ctx.stand
    ctx.ensure_home()
    ctx.ln_gate()
    safety.fund_b(st, places.B_COINS_SAT)
    places.ensure_place(ctx)
    name = places.place_files(ctx)[0]
    since = places.connect_and_leave(ctx)
    left = wait_away(ctx)
    read = places.incoming(ctx, since)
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
    note = [n['id'] for n in away.shade(ctx) if n['id'] == safety.INCOMING_ID]
    places.nav(ctx, 'Wallet')
    return [c, Check('s19.list', rows > 0, f'{rows} channel row(s) on the Channels tab', diagnostic=True),
            Check('s19.note_gone', not note, f'the notification id {safety.INCOMING_ID} after the Channels tab was opened: '
                  f'{"still there" if note else "gone"}', diagnostic=True),
            Check('s19.left', True, 'after HOME Android resumed {} ({} read(s), {} s); B opened its channel 1 s later'.format(
                *left), diagnostic=True)]
