"""S10 place-add-file-saf (inventory §4 В, P1; BR-259, BR-429; brief acceptance 1–3; plan v2 D3, D4 + checks E6, E7; critic
§2i, §3.3): a file place made through Android's own «Save to» window keeps the app's access after the process dies, and
what is written there is a channel backup only the wallet's secret opens.

Stand Ф1 (+ Ф6): W1 with its channels. The state is PRODUCED (E6): every place unticked on the page and the Download
folder emptied first. Path (measured, report P1): Settings → Channel backup → «A file you choose» → DocumentsUI: the
device storage → Download → SAVE (the app's suggested name) → «This file is in the phone’s memory…» → No; «Add another
file» → the same → Yes. Then `am force-stop`, start, unlock; B pays a 300 sat request made in the app (the backup round
that rewrites the places, P6).
Named checks:
  s10.place.persisted ← fault s10-no-persist [py] (qesaf.AndroidDocuments.persist takes no persistable permission):
                        Android's URI grants (`dumpsys activity permissions`) gained exactly the documents of the two
                        files the folder gained (their URIs built from the names the shell lists), persisted read+write;
  s10.file.decoded    ← fault s10-backup-key-xpub [py] (the backup key from the xpub, in the writer and REF's reader):
                        each file, read by the decoder PINNED to v1.0.3 with the key of the seed, is a keyed package
                        whose channel ids are exactly the stand's channels (B's and the Ci's, as the peers report them),
                        and the xpub does not open it (the legacy format).
Checked, not proven by a fault of its own (critic §3.1): s10.file.rewritten — both files rewritten after the force-stop
(critic §2i: without the persisted grant the process that died took its access with it; red under s10-no-persist too).
Diagnostics: the page's state card, the provider name on the rows, the app's «written and read back» lines.
"""
import time

from emutest import away, places, safety
from emutest.device import HarnessError, find
from emutest.runner import Check

ID = 'S10'
TITLE = 'place-add-file-saf'
FAULTS = {'s10-no-persist': 's10.place.persisted', 's10-backup-key-xpub': 's10.file.decoded'}
STIMULI = ()
SETTLES_B = True
PAY_SAT = 300
REWRITE_S = 60


def grants(ctx) -> dict:
    return safety.uri_grants(ctx.dev.shell('dumpsys activity permissions', check=False))


def expected_ids(st) -> list:
    return sorted([st.f1['channel_id']] + [e['channel_id'] for e in st.f6])


def judge_decoded(answers: dict, want: list):
    """answers: {file name: the pinned decoder's answer}; want: the stand's channel ids"""
    bad = []
    for name, a in sorted(answers.items()):
        if a.get('kind') != 'keyed' or a.get('ids') != want or a.get('xpub_opens'):
            same = 'the stand\'s' if a.get('ids') == want else 'not the stand\'s'
            bad.append(f'{name}: kind {a.get("kind")}, {len(a.get("ids") or [])} ids ({same}), '
                       f'xpub opens: {a.get("xpub_opens")}')
    if not answers:
        bad.append('no file to read')
    return (not bad), ('' if not bad else 'expected each place file keyed by the seed, holding exactly the stand\'s '
                       f'{len(want)} channels, not opened by the xpub (decoder of v1.0.3): ' + '; '.join(bad))


def run(ctx):
    st = ctx.stand
    ctx.ensure_home()
    ctx.ln_gate()
    cleared = places.clear(ctx)
    before = grants(ctx)
    places.open_page(ctx)
    f_no = places.add_file(ctx, synced=False)
    f_yes = places.add_file(ctx, synced=True)
    time.sleep(3)
    its = ctx.tree()
    card = [it.get('text') for it in its if it.get('text') in ('Backup only on this phone', 'Channel backup written')]
    after = grants(ctx)
    ok, msg = safety.judge_persisted(before, after, [f_no, f_yes])
    checks = [Check('s10.place.persisted', ok, msg)]
    if not ok:
        checks[0].evidence = ctx.save_evidence('s10-persisted', screenshot=False)
    written = places.downloads(ctx)
    places.leave_page(ctx)
    ctx.boot()                                       # force-stop, start, unlock: the process that took the grants is gone
    bolt11 = away.create_ln_request(ctx, PAY_SAT)
    away.back_home(ctx)
    r = st.b.lnpay(bolt11, timeout=60)
    if not r.get('success'):
        raise HarnessError(f'S10: B could not pay the request (the stimulus of the round): {r.get("log", [])[-1:]}')
    st.b.settled()
    now, t0 = {}, time.time()
    while time.time() - t0 < REWRITE_S:
        now = places.downloads(ctx)
        if all(now.get(f) not in (None, written.get(f)) for f in (f_no, f_yes)):
            break
        time.sleep(2)
    same = [f for f in (f_no, f_yes) if now.get(f) in (None, written.get(f))]
    checks.append(Check('s10.file.rewritten', not same, '' if not same else
                        f'expected both place files rewritten by the round after the force-stop; unchanged: {same}'))
    answers = {}
    for f in (f_no, f_yes):
        data = ctx.dev.adb('exec-out', f"cat '{places.DOWNLOAD}/{f}'", check=False)
        answers[f] = st.decode(data)
    want = expected_ids(st)
    ok, msg = judge_decoded(answers, want)
    checks.insert(1, Check('s10.file.decoded', ok, msg))
    log = '\n'.join(ctx.dev.app_log(ctx.dev.pid() or 0))
    checks += [Check('s10.cleared', True, f'{cleared} place(s) unticked before the run', diagnostic=True),
               Check('s10.card', bool(card), f'state card: {card}', diagnostic=True),
               Check('s10.log.written', 'written and read back' in log,
                     f'{log.count("written and read back")} «written and read back» line(s) since the boot',
                     diagnostic=True),
               Check('s10.files', True, f'{f_no} (No), {f_yes} (Yes); seq {[answers[f].get("seq") for f in (f_no, f_yes)]}',
                     diagnostic=True)]
    return checks
