"""S26 update-over-previous-release (BR-644, track emu-update): the app updated over the previous release keeps the
wallet, its history, the channel, the saved request, the on-chain coins and the place of the channel backup.

The previous release is the release REF updates (BR-651: the highest tag v<a>.<b>.<c> that is a proper ancestor of REF,
emu.py default_previous; `make smoke|prove … PREVIOUS=<ref>` overrides it for a run of its own, which the release gate
refuses), its test APK found or built by run.sh like REF's and checked against it (emu.py check-previous). Stand Ф1 (B),
its own line in sessions.txt: every run uninstalls the app (S26 starts from a fresh install of the previous release, so nothing
of an earlier run or of W1 is left on the device) — after it only S26 may run (F7).
Path (emutest/update.py): the app uninstalled, the previous APK installed, a config without a wallet; the new-wallet
wizard of THAT build restores W2, a seed drawn for the run (name w1, password 135791, as Ф7's); bitcoind pays W2's first
address FUND_SAT; a file place made on Settings → Channel backup (S10's steps); a channel of OPEN_SAT to B from the
app's own window (S11's steps), mined until OPEN; W2 pays B's request of OUT_SAT (a `lightning:` intent); the app makes a
request of BACK_SAT and B pays it; the app makes a request of SAVED_SAT that stays unpaid. Read on that build: the
History, the Channels tab, the requests page, Home's on-chain part, the place's row and its file — each against the hand
values below (a premise: a mismatch is a harness error, it is the old build's). The app stopped; REF's APK installed with
`adb install -r` (the same package and debug key: never an uninstall, never a clear); the first start (p4a unpacks the
new code), a fault `prove` runs overlaid then; the wallet opened with its password.
Expected values by hand, from the scenario's own steps: the History's rows «+1 000 000» (the funding), «−fee»
(the opening: its fee alone — the 400 000 stay the person's, in the channel; the fee read from bitcoind), «−150 000» (W2 → B), «+40 000» (B → W2); one channel
«Open» of «400 000»; the request of «7 777» listed; Home's on-chain FUND_SAT − OPEN_SAT − fee, and bitcoind's UTXO set of
W2's descriptors says the same (a premise).
Named checks:
  s26.opens    — Android: the package is REF's versionName over the previous one, the same first install time; the wallet
                 opens with its password to Home (no wizard, no error) ← fault s26-fresh-install [harness] (the track's
                 own break: REF installed after an uninstall — the data gone, the wizard instead of the wallet);
  s26.history  — the History's signed amounts are the hand values ← fault s26-history-empty [py];
  s26.channel  — one channel «Open» of «400 000», and a payment of AFTER_SAT over it to B succeeds (B: Paid, +AFTER_SAT)
                 ← fault s26-channels-lost [py] (the wallet's channels dropped when the file is loaded);
  s26.request  — the request of «7 777» still listed and still waiting to be paid («Expires in …»), the list as before ← fault s26-requests-dropped [py];
  s26.balance  — Home's on-chain amount is the hand value ← fault s26-balance-zero [py];
  s26.backup   — the place's row still ticked, the same file and the same answer on copying, its file written after the payment ← fault
                 s26-place-forgotten [py] (the backup's record dropped when the file is loaded).
After a red s26.opens nothing else is read (the others `missing`). The premise that the app before the update IS the
previous release (versionName and the code of its APK: version.pyc, or the file check-previous chose) is a harness error when it fails: S26 never passes
on REF alone.
Diagnostics: the seconds of the steps, the versions and times Android reports, the seed's draws, the funding's fee.
"""
import time

from emutest import away, br31, places, restore, update
from emutest.device import HarnessError, find
from emutest.peer import PR_PAID
from emutest.runner import Check
from emutest.stand import RpcError

ID = 'S26'
TITLE = 'update-over-previous-release'
INSTALLS_PREVIOUS = True         # it installs the release REF updates before REF (BR-651: emu.py previous_of names it)
BOOTS = True                     # the scenario installs and starts the app itself (a fault is overlaid after the update)
F7 = True                        # it uninstalls the app: the stand's W1 is gone from the device, only S26 runs after it
FAULTS = {'s26-fresh-install': 's26.opens', 's26-history-empty': 's26.history', 's26-channels-lost': 's26.channel',
          's26-requests-dropped': 's26.request', 's26-balance-zero': 's26.balance', 's26-place-forgotten': 's26.backup'}
STIMULI = ()
SETTLES_B = False                # its payments go over its own channel with B (its own Peer), never over Ф1's
FUND_SAT = 1_000_000
OPEN_SAT = 400_000
OUT_SAT = 150_000                # W2 → B before the update
BACK_SAT = 40_000                # B → W2 before the update
SAVED_SAT = 7_777                # the request left unpaid
AFTER_SAT = 60_000               # W2 → B after the update
MEMO = 's26 xqz'                 # BR-462 F1: no BIP39 word


def hand_history(fee: int) -> list:
    f = br31.format_sat
    # the opening is shown as its fee alone: the coins moved into the channel stay the person's (measured on 1.3.1 and
    # base fa57c8f18, smoke fa57c8f18-20261217-170449: «-920» for a fee of 920 sat; the wallet's full history)
    return ['+' + f(FUND_SAT), '-' + f(fee), '-' + f(OUT_SAT), '+' + f(BACK_SAT)]


def missing(cid, why):
    return Check(cid, False, f'not reached: {why}', kind='missing')


def run(ctx):
    """bitcoind refusing a call is this scenario's harness error (its results kept), never the session's"""
    try:
        return _run(ctx)
    except RpcError as e:
        raise HarnessError(f'S26: {e}')


def _run(ctx):
    st = ctx.stand
    prev = getattr(ctx.args, 'previous', None)
    if not prev or not prev.get('apk'):
        raise HarnessError('S26: no previous release in run.json (run.sh / emu.py check-previous)')
    m = ctx.measure.setdefault('S26', {})
    m.setdefault('previous', {k: prev.get(k) for k in ('ref', 'commit', 'version_name', 'version_code', 'sha256')})
    if ctx.mapper is None:
        ctx.ensure_home()                        # the taps' calibration, on REF's «Open Wallet» with the stand's W1
    update.check_derivation(ctx)
    steps, t0 = {}, time.time()

    def step(name):
        steps[name] = round(time.time() - t0, 1)

    # --- the previous release: a fresh install, W2 restored, the person's money moves ---
    update.install_previous(ctx, prev)
    step('previous_installed')
    words, draws = update.draw_seed(update.load_words(f'{ctx.work}/ref/electrum/wordlist/english.txt'),
                                    update.old_words(f'{ctx.work}/ref'), avoid={w.lower() for w in st.seed_words})
    restore.restore_wizard(ctx, words=words)
    if restore.restore_page(ctx.tree()) is not None:
        restore.tap_named(ctx, restore.LATER)
    if not ctx.wait_for(lambda its: find(its, name='homePartOnchain') or None, 30):
        raise HarnessError('S26: no Home after the wizard (and its restore step)')
    step('restored')
    update.fund(ctx, words, FUND_SAT)
    step('funded')
    places.open_page(ctx)
    name = places.add_file(ctx, synced=True)
    places.leave_page(ctx)
    step('place')
    ch = update.open_channel(ctx, OPEN_SAT)
    peer, fee = ch['peer'], ch['fee']
    step('channel')
    out = update.app_pays(ctx, peer, OUT_SAT, MEMO)
    if out['status'] != PR_PAID or out['after'] - out['before'] != OUT_SAT:
        raise HarnessError(f'S26: the previous release\'s payment of {OUT_SAT} sat to B: {out}')
    back = update.b_pays(ctx, peer, BACK_SAT)
    if back['before'] - back['after'] != BACK_SAT:
        raise HarnessError(f'S26: B\'s payment of {BACK_SAT} sat: B\'s side {back}')
    away.create_ln_request(ctx, SAVED_SAT)
    away.back_home(ctx)
    step('payments')
    m.setdefault('runs', []).append({'seed_draws': draws, 'funding_fee': fee, 'blocks_to_open': ch['mined']})

    # --- the reads on the previous release (premises against the hand values) ---
    want_hist = hand_history(fee)
    want_cap = br31.format_sat(OPEN_SAT)
    want_bal = br31.format_sat(FUND_SAT - OPEN_SAT - fee)
    if update.onchain_sat(words) != FUND_SAT - OPEN_SAT - fee:
        raise HarnessError(f'S26: bitcoind holds {update.onchain_sat(words)} sat for W2, by hand '
                           f'{FUND_SAT - OPEN_SAT - fee}')
    before = {'history': update.read_history(ctx), 'channels': update.read_channels(ctx),
              'requests': update.read_requests(ctx),
              'onchain': update.wait_onchain(ctx, want_bal, bound=30), 'place': update.read_place(ctx)}
    premise = []
    if sorted(before['history']) != sorted(want_hist):
        premise.append(f'History {before["history"]}, by hand {want_hist}')
    if len(before['channels']) != 1 or 'Open' not in before['channels'][0] or want_cap not in before['channels'][0]:
        premise.append(f'channels {before["channels"]}')
    if not [r for r in before['requests'] if update.amount_in(r, SAVED_SAT)]:
        premise.append(f'requests {before["requests"]}')
    if want_bal not in before['onchain']:
        premise.append(f'Home on-chain {before["onchain"]}, by hand {want_bal}')
    if len(before['place']['rows']) != 1 or not before['place']['rows'][0]['checked']:
        premise.append(f'place rows {before["place"]["rows"]}')
    if premise:
        ctx.save_evidence('s26-premise')
        raise HarnessError('S26: on the previous release ' + '; '.join(premise))
    step('read_before')

    # --- the update ---
    pkg = update.update(ctx, ctx.args.apk, fresh=ctx.options.get('update') == 'fresh')
    m.setdefault('packages', []).append(pkg)
    if not m.get('dumpsys_recorded'):             # once: Android's package record after the update, for the cells
        dump = ctx.dev.shell('dumpsys package app.platurum.test.electrum', check=False)
        at = dump.find('Packages:')
        ctx.write_text('s26-dumpsys-package.txt', '\n'.join(dump[max(at, 0):].split('\n')[:60]))
        m['dumpsys_recorded'] = 's26-dumpsys-package.txt'
    first = update.start_updated(ctx)
    opened = update.open_wallet(ctx, first)
    step('opened')
    ok, msg = update.judge_opens(pkg, prev, opened)
    if ok and update.device_sha(ctx, f'files/app/{update.marker(prev)}') != prev['ref_version_pyc']:
        raise HarnessError(f'S26: after the update the app does not run REF\'s code ({update.marker(prev)})')
    c = Check('s26.opens', ok, msg)
    if not ok:
        c.evidence = ctx.save_evidence('s26-opens')
        return [c] + [missing(x, 'the wallet did not open after the update')
                      for x in ('s26.history', 's26.channel', 's26.request', 's26.balance', 's26.backup')]
    checks = [c]

    # --- the reads after the update ---
    hist = update.read_history(ctx)
    ok, msg = update.judge_history(before['history'], hist, want_hist)
    c = Check('s26.history', ok, msg)
    if not ok:
        c.evidence = ctx.save_evidence('s26-history')
    checks.append(c)
    reqs = update.read_requests(ctx)
    ok, msg = update.judge_request(before['requests'], reqs, SAVED_SAT)
    c = Check('s26.request', ok, msg)
    if not ok:
        c.evidence = ctx.save_evidence('s26-request')
    checks.append(c)
    shown = update.wait_onchain(ctx, want_bal, bound=30)
    ok, msg = update.judge_balance(shown, want_bal)
    c = Check('s26.balance', ok, msg)
    if not ok:
        c.evidence = ctx.save_evidence('s26-balance')
    checks.append(c)
    place = update.read_place(ctx)
    sha_before = update.settled_sha(ctx, name)
    rows = update.read_channels(ctx)
    paid = None
    if len(rows) == 1 and 'Open' in rows[0] and want_cap in rows[0]:
        try:
            peer.wait_live(ch['node'])
            paid = update.app_pays(ctx, peer, AFTER_SAT, MEMO)
        except HarnessError as e:                    # B never saw the app's node live: the payment cannot be made
            if 'live channel' not in str(e):
                raise
            paid = {'status': None, 'before': None, 'after': None, 'note': str(e)}
    ok, msg = update.judge_channel(rows, want_cap, paid, AFTER_SAT)
    c = Check('s26.channel', ok, msg)
    if not ok:
        c.evidence = ctx.save_evidence('s26-channel')
    checks.append(c)
    if paid and paid['status'] == PR_PAID:
        sha_after = update.wait_rewritten(ctx, name, sha_before)
        ok, msg = update.judge_backup(before['place'], place, name, sha_before, sha_after)
        c = Check('s26.backup', ok, msg)
    else:
        ok, msg = update.judge_backup(before['place'], place, name, sha_before, 'not judged')
        c = Check('s26.backup', ok, msg) if not ok else missing('s26.backup', 'no payment after the update')
    if not ok:
        c.evidence = ctx.save_evidence('s26-backup')
    checks.append(c)
    step('read_after')
    m['runs'][-1]['steps'] = steps
    checks.append(Check('s26.steps', True, f'seconds from the start: {steps}', diagnostic=True))
    return checks
