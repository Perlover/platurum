"""S18 place-persist-after-reboot (inventory §4 В, P1, row place-persist-after-reboot; BR-259; BR-553): a place file chosen
once is still the app's after the phone restarted — the next payment is written there.

Stand Ф1. Every place unticked and Download emptied (places.clear, as S10); one new file made by DocumentsUI in Download
(«Yes»), written by its first round; at least 20 s between the file's choice and the reboot: Android puts a persisted URI
grant on its disk with a delay (~10 s by AOSP's UriGrantsManagerService, not measured here) and a reboot before that loses
it for a healthy app too. `adb reboot` (ctx.reboot: B settled, a new boot, the Wi-Fi's route, B rid of the dead
connection). Android's grants read before any start of the app; the app started and unlocked, live with B; a 300 sat
request made in the app; B pays, settled; the file polled (≤ 60 s).
Named check: s18.after_reboot ← fault s18-no-persist [py] (qesaf.AndroidDocuments.persist takes no persistable permission:
S10's fault, under its own id) — Android still holds the persisted read+write grant of the file's document; after the
payment the file was rewritten and its state record is B's ctn, clean (the decoder pinned to v1.0.3); the Channels tab does
not say «No access to the backup place» (safety.judge_after_reboot).
The row's other half (a force-stop instead of the reboot) is S10's: s10.file.rewritten, red under s10-no-persist.
Diagnostics: the seconds of the reboot and of B's notice; the backup's row of the Channels tab.
"""
import time

from emutest import away, places, safety
from emutest.device import HarnessError
from emutest.runner import Check

ID = 'S18'
TITLE = 'place-persist-after-reboot'
FAULTS = {'s18-no-persist': 's18.after_reboot'}
STIMULI = ()
SETTLES_B = True
PAY_SAT = 300
GRANT_ON_DISK_S = 20      # the docstring: Android's delayed write of the persisted grants
WRITE_S = 60


def run(ctx):
    st = ctx.stand
    ctx.ensure_home()
    ctx.ln_gate()
    places.clear(ctx)
    places.open_page(ctx)
    name = places.add_file(ctx, synced=True)
    chosen = time.time()
    places.leave_page(ctx)
    while places.downloads(ctx).get(name) in (None, places.DOCS_EMPTY):
        if time.time() - chosen > WRITE_S:
            raise HarnessError(f'S18: the new place file {name} was never written before the reboot')
        time.sleep(1)
    time.sleep(max(0.0, GRANT_ON_DISK_S - (time.time() - chosen)))
    c0 = st.b.settled()['remote_ctn']
    took = ctx.reboot()
    grants = safety.uri_grants(ctx.dev.shell('dumpsys activity permissions', check=False))
    written = places.downloads(ctx).get(name)
    ctx.boot()
    ctx.ln_gate()
    bolt11 = away.create_ln_request(ctx, PAY_SAT)
    away.back_home(ctx)
    r = st.b.lnpay(bolt11, timeout=60)
    if not r.get('success'):
        raise HarnessError(f'S18: B could not pay the request (the stimulus of the round): {r.get("log", [])[-1:]}')
    c1 = st.b.settled()['remote_ctn']
    record, t0 = None, time.time()
    while time.time() - t0 < WRITE_S:
        record = places.state_record(places.read_backup(ctx, name), st.f1['channel_id'])
        if record == (c1, 'clean'):
            break
        time.sleep(1)
    now = places.downloads(ctx).get(name)
    places.nav(ctx, 'Channels')
    time.sleep(2)
    row = places.state_row(ctx.tree())
    places.nav(ctx, 'Wallet')
    read = {'uri': safety.download_uri(name), 'grants': grants, 'rewritten': now is not None and now != written,
            'state': safety.judge_state(c0, c1, record), 'title': row['title']}
    ok, msg = safety.judge_after_reboot(read)
    c = Check('s18.after_reboot', ok, msg)
    if not ok:
        c.evidence = ctx.save_evidence('s18-after-reboot', screenshot=False)
    return [c, Check('s18.reboot', True, f'{took}; ctn {c0} → {c1}', diagnostic=True),
            Check('s18.card', row['title'] == safety.WRITTEN_TITLE, f'the row: {row}', diagnostic=True)]
