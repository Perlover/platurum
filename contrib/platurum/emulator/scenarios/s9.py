"""S9 ln-received-background-notification (inventory §4 Б, P1; BR-167; brief acceptance 1–3; plan v2 D5, D13): a
Lightning payment received while the app is away gets its own notification at once.

Stand Ф1. The live gate first (D4'(c)). Its own request (D5: 210 sat, not S8's 120 — S8's «Payment received» can never
pass S9), the page closed, HOME; the app stays alive by its own fresh request's hold (BR-157). At +60 s B pays; the
shade is read every 0.5 s for 10 s.
Expected (D13): a notification of the app with an id in 100…109 (qeapp.py TX_NOTIFICATION_IDS, BR-161), its text
«Payment received: 210 sat» (210 = the amount typed; spaces normalized), posted after the payment began — its `when=`
(the Builder's build time on the device clock: no setWhen) ≥ the device's `date +%s` read right before B's `lnpay`.
Named check (D3): s9.notif.received ← fault s9-no-bg-notify [py] (TxNotifier: no announce while not seen). The shade
answering without that notification is an assertion; B not paying is a harness error (the payment is the stimulus).
Diagnostics: the log line «a received payment announced in the background»; back in front, no second notification.
"""
import time

from emutest import away
from emutest.device import HarnessError
from emutest.runner import Check

ID = 'S9'
TITLE = 'ln-received-background-notification'
FAULTS = {'s9-no-bg-notify': 's9.notif.received'}
STIMULI = ()
SETTLES_B = True
SAT = 210
PAY_AT_S = 60
READ_S = 10
WANT = f'Payment received: {SAT} sat'


def matching(notes, since_ms):
    return [n for n in notes if n['id'] in away.RECEIVED_IDS and n['text'] == WANT and (n['when'] or 0) >= since_ms]


def judge(seen, since_ms) -> Check:
    """seen: the app's notifications as Android lists them; since_ms: the device time before B's lnpay"""
    got = matching(seen, since_ms)
    ok = len(got) == 1
    return Check('s9.notif.received', ok, '' if ok else
                 f'expected one notification id 100…109 «{WANT}» posted after the payment (when ≥ {since_ms}); got '
                 f'{len(got)}; the app\'s notifications: {[(n["id"], n["text"], n["when"]) for n in seen]}')


def run(ctx):
    b = ctx.stand.b
    ctx.ensure_home()
    ctx.ln_gate()
    bolt11 = away.create_ln_request(ctx, SAT)
    away.leave(ctx)
    time.sleep(PAY_AT_S)
    since = away.device_ms(ctx)
    r = b.lnpay(bolt11, timeout=60)
    if not r.get('success'):
        away.come_back(ctx)
        raise HarnessError(f'S9: B could not pay the request (the stimulus): {r.get("log", [])[-1:]}')
    t0 = time.time()
    got, seen = [], []
    while time.time() - t0 < READ_S:
        seen = away.shade(ctx)
        got = matching(seen, since)
        if got:
            break
        time.sleep(0.5)
    checks = [judge(seen, since)]
    away.come_back(ctx)
    b.balance_sat()                                   # settled before anything may stop the app (D4'(e))
    log = '\n'.join(ctx.dev.app_log(ctx.dev.pid() or 0))
    checks.append(Check('s9.log.announced', 'a received payment announced in the background' in log, '',
                        diagnostic=True))
    time.sleep(5)
    again = [n for n in away.shade(ctx) if n['id'] in away.RECEIVED_IDS and n['text'] == WANT]
    checks.append(Check('s9.no_repeat', len(again) <= 1, f'{len(again)} after the return', diagnostic=True))
    return checks
