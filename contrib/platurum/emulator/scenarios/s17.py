"""S17 state-written-after-payment (inventory §4 В, P1, row state-written-after-payment; BR-267; BR-553): after every payment
the place file holds the channel's newest state — the one a restore may close the channel with; an older one is a state
the peer may punish. Also when the app is away: Qt is stopped then, and the round must not depend on it.

Stand Ф1. A written file place (none → one made on the page as in S10); the state record of the stand's channel in it read
by the decoder PINNED to v1.0.3 (stand/backupdecode.py, critic §3.3) and waited for until it is B's ctn (≤ 60 s, else a
harness error: the state before the payment is produced, not assumed).
Front: a 300 sat request made in the app, Home; B pays; B settled; the file polled (≤ 60 s).
Away: a second request, its page closed, HOME; Android resumes another activity (else a harness error); B pays; B settled;
the file polled (≤ 60 s) BEFORE the app is opened again.
Named checks (safety.judge_state: the record is B's `remote_ctn` — its count of the app's commitments, `list_channels` —
which grew over the payment, and it is `clean`):
  s17.state.front ← fault s17-first-states [py] (QEChannelBackup._package_facts keeps the state records of its first round —
                    the inventory's fault);
  s17.state.away  ← fault s17-away-no-round [py] (the track's own, cell rule 6: no round runs while the app is not in front).
Diagnostics: the seconds from B's settled payment to the file (the inventory's «10 s»: a duration, recorded, never
asserted); the row «Channel backup written · <time>» of the Channels tab.
"""
import time

from emutest import away, places, safety
from emutest.device import PKG, HarnessError
from emutest.runner import Check

ID = 'S17'
TITLE = 'state-written-after-payment'
FAULTS = {'s17-first-states': 's17.state.front', 's17-away-no-round': 's17.state.away'}
STIMULI = ()
SETTLES_B = True
PAY_SAT = 300
WRITE_S = 60


def wait_record(ctx, name: str, want: int):
    """polls the file until its record of the stand's channel is (want, 'clean'); (the last record read, the seconds)"""
    t0 = time.time()
    while True:
        got = places.state_record(places.read_backup(ctx, name), ctx.stand.f1['channel_id'])
        if got == (want, 'clean') or time.time() - t0 > WRITE_S:
            return got, round(time.time() - t0, 1)
        time.sleep(1)


def pay(ctx, bolt11: str) -> int:
    """B pays; its ctn of the app's commitment once settled"""
    r = ctx.stand.b.lnpay(bolt11, timeout=60)
    if not r.get('success'):
        raise HarnessError(f'S17: B could not pay the request (the stimulus): {r.get("log", [])[-1:]}')
    return ctx.stand.b.settled()['remote_ctn']


def run(ctx):
    st = ctx.stand
    ctx.ensure_home()
    ctx.ln_gate()
    places.ensure_place(ctx)
    name = places.place_files(ctx)[0]
    c0 = st.b.settled()['remote_ctn']
    got, _s = wait_record(ctx, name, c0)
    if got != (c0, 'clean'):
        raise HarnessError(f'S17: before any payment the place file holds {got}, B has ctn {c0}')

    bolt11 = away.create_ln_request(ctx, PAY_SAT)
    away.back_home(ctx)
    c1 = pay(ctx, bolt11)
    front, front_s = wait_record(ctx, name, c1)
    ok, msg = safety.judge_state(c0, c1, front)
    checks = [Check('s17.state.front', ok, msg)]
    if not ok:
        checks[0].evidence = ctx.save_evidence('s17-front', screenshot=False)

    bolt11 = away.create_ln_request(ctx, PAY_SAT)
    away.leave(ctx)
    time.sleep(3)
    c2 = pay(ctx, bolt11)
    back, back_s = wait_record(ctx, name, c2)
    resumed = safety.resumed_activity(ctx.dev.shell('dumpsys activity activities', check=False))
    if resumed and resumed.startswith(PKG + '/'):
        raise HarnessError(f'S17: the app was in front while the file was read ({resumed})')
    ok, msg = safety.judge_state(c1, c2, back)
    checks.append(Check('s17.state.away', ok, msg))
    away.come_back(ctx)
    away.back_home(ctx)
    places.nav(ctx, 'Channels')
    row = ctx.wait_for(lambda its: (lambda r: r if r['title'] == safety.WRITTEN_TITLE else None)(places.state_row(its)), 30) \
        or places.state_row(ctx.tree())
    places.nav(ctx, 'Wallet')
    return checks + [
        Check('s17.seconds', True, f'ctn {c0} → {c1} → {c2}; in the file {front_s} s (front) and {back_s} s (away) after B '
              'settled', diagnostic=True),
        Check('s17.card', row['title'] == safety.WRITTEN_TITLE, f'the row: {row}', diagnostic=True)]
