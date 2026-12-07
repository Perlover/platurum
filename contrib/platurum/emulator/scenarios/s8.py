"""S8 hold-on-create-paid-away (inventory §4 Б, P1; BR-157, BR-168; brief acceptance 1–3; plan v2 D5, D6, F12d, E15):
a Lightning request made in the app holds the wallet while the user is away — B pays it at +180 s and the payment
goes through.

Stand Ф1. The live gate first (D4'(c)). The state is PRODUCED, never guarded on: no hold notification (id 2) before the
request — waited for up to 180 s (E15: S7's outgoing hold ends at a later tick), else a harness error; at the end any
still-unpaid request of this run is paid by B with the app in front (F12d), so no fresh request resumes a hold at the
next boot.
Path: Receive → 120 (digits) → Lightning → the page → a tap on the QR → its bolt11 → Back (the page closed: its own
600 s hold released, D6 — straight HOME from the page would keep the app alive under the fault) → HOME → every 5 s the
shade and the process → at +180 s B `lnpay` → 40 s more → back.
Expected values from B (D4): `lnpay` returns success, and B's side, read settled, is the side before − 120 exactly (a
direct channel: no fee) — 120 is the amount typed.
Named check (D3): s8.away.paid ← fault s8-no-hold-on-create [py] (qewallet.py createRequest: no hold noted → peers
paused ~2 s after Home, frozen at ~13 s, the payer fails fast — hold-on-create's measurement). B answering
`success: false` is an assertion (D13); B not answering is a timeout.
Diagnostics: id 2 «Waiting for 1 payment» within 10 s of the request; the process never frozen before the payment; id 2
gone after; the hold's log lines.
"""
import time

from emutest import away
from emutest.peer import OracleTimeout
from emutest.runner import Check

ID = 'S8'
TITLE = 'hold-on-create-paid-away'
FAULTS = {'s8-no-hold-on-create': 's8.away.paid'}
STIMULI = ()
SETTLES_B = True
SAT = 120
PAY_AT_S = 180
AFTER_S = 40
SAMPLE_S = 5


def judge(paid, before, after) -> Check:
    """B's lnpay outcome and B's side before and after, read settled"""
    ok = paid is True and before - after == SAT
    return Check('s8.away.paid', ok, '' if ok else
                 f'expected B\'s lnpay at +{PAY_AT_S} s away to succeed and B\'s side −{SAT} sat; got success={paid}, '
                 f'B\'s side {before} → {after} ({after - before:+d})')


def run(ctx):
    b = ctx.stand.b
    ctx.ensure_home()
    ctx.ln_gate()
    waited = away.wait_no_hold(ctx)
    before = b.balance_sat()
    bolt11 = away.create_ln_request(ctx, SAT)
    t_req = time.time()
    away.leave(ctx)
    t0 = time.time()
    samples = []
    while time.time() - t0 < PAY_AT_S:
        n = [x for x in away.shade(ctx) if x['id'] == away.HOLD_ID]
        samples.append({'t': round(time.time() - t0, 1), 'hold': n[0]['text'] if n else None,
                        **away.process(ctx)})
        time.sleep(SAMPLE_S)
    paid = None
    checks = []
    try:
        r = b.lnpay(bolt11, timeout=60)
        paid = bool(r.get('success'))
        after = b.balance_sat()
    except OracleTimeout as e:
        checks.append(Check('s8.away.paid', False, f'B did not answer: {e}', kind='timeout'))
        after = None
    t1 = time.time()
    while time.time() - t1 < AFTER_S:
        n = [x for x in away.shade(ctx) if x['id'] == away.HOLD_ID]
        samples.append({'t': round(time.time() - t0, 1), 'hold': n[0]['text'] if n else None, **away.process(ctx)})
        time.sleep(SAMPLE_S)
    away.come_back(ctx)
    if after is not None:
        checks.append(judge(paid, before, after))
    if not paid:
        # the leftover is paid only once B sees the channel live again (fix round 1): `come_back`'s fixed sleep can
        # end before the resumed peers re-establish it — B's lnpay then fails without an HTLC, pay_leftovers swallows
        # that, and the unpaid request's hold blocks the next run (prove's green-after: a harness error)
        ctx.ln_gate()
        away.pay_leftovers(ctx, [bolt11])
        b.balance_sat()
    first = [s for s in samples if s['hold']]
    checks.append(Check('s8.hold.shown', bool(first) and first[0]['t'] <= 10,
                        f'id {away.HOLD_ID} «{first[0]["hold"]}» at +{first[0]["t"]} s' if first else
                        f'no notification id {away.HOLD_ID}',
                        diagnostic=True))
    frozen = [s['t'] for s in samples if s.get('frozen') and s['t'] < PAY_AT_S]
    checks.append(Check('s8.process.not_frozen', not frozen, f'isFrozen=true at +{frozen[:3]} s' if frozen else
                        f'isFrozen=false in {len(samples)} samples to +{PAY_AT_S} s', diagnostic=True))
    checks.append(Check('s8.precondition', True, f'no hold after {waited:.0f} s; request made '
                                                 f'{t0 - t_req:.1f} s before HOME', diagnostic=True))
    return checks
