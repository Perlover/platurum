"""S21 restore-step-first-run (inventory §4 В, P1, row restore-step-first-run; BR-259; track emu-restore, plan v3 S21 + G1): a
wallet restored from its words opens the step «Get your Lightning funds back» once; «Later» puts it off for good.

Ф7 (emutest/restore.py): the old phone's copies kept once per session, then the new phone — `pm clear`, a config without
a wallet, the new-wallet wizard restores W1 from the stand's seed (name w1, password 135791). After «Finish» the wallet
shows Home or the step. Absence is read after a positive event, never by a stopwatch: a round of the tabs (Settings →
Wallet) on the GUI thread runs after the step's Qt.callLater; a restore page found over Home at any point is the value the
check reads (G1), never a harness error.
Named checks:
  s21.step  ← fault s21-no-pending [py] (qewizard.prepare_new_wallet_db marks nothing): the restore page with the title, the
              three source rows and the line «You can come back to this in Settings → “Channel backup”.» (safety.STEP_*,
              msgids of platurum.pot); after «Later» and a round of the tabs the page is gone;
  s21.later ← fault s21-later-keeps [py] (QEChannelRestore.later skips nothing): the second start (force-stop, start,
              unlock) ends on Home, and after a round of the tabs no restore page.
Diagnostics: what the first start ended on; the Google Drive row (only where the cloud works).
"""
from emutest import restore, safety
from emutest.device import find
from emutest.runner import Check

ID = 'S21'
TITLE = 'restore-step-first-run'
BOOTS = True          # the scenario starts the app itself (the new phone): a fault is overlaid again after `pm clear`
F7 = True
FAULTS = {'s21-no-pending': 's21.step', 's21-later-keeps': 's21.later'}
STIMULI = ()


def run(ctx):
    restore.new_phone(ctx)
    first = 'restore_step' if restore.restore_page(ctx.tree()) is not None else 'home'
    page = first == 'restore_step' or restore.round_of_tabs(ctx)
    read = restore.step_read(ctx.tree()) if page else {'page': False, 'title': None, 'rows': [], 'line': False}
    cloud = bool(page and find(ctx.tree(), name='channelBackupRestoreCloud'))
    if page:
        restore.tap_named(ctx, restore.LATER)
        if not ctx.wait_for(lambda its: find(its, name='homePartOnchain') or None, 30):
            read['after_later'] = restore.restore_page(ctx.tree()) is not None
        else:
            read['after_later'] = restore.round_of_tabs(ctx)
    ok, msg = safety.judge_step(read)
    step = Check('s21.step', ok, msg)
    if not ok:
        step.evidence = ctx.save_evidence('s21-step', screenshot=False)
    ctx.boot(also=lambda its: 'restore_step' if restore.restore_page(its) is not None else None)
    second = {'outcome': ctx.boot_outcome, 'title': None, 'after_round': False}
    if second['outcome'] == 'home':
        second['after_round'] = restore.round_of_tabs(ctx)
    if second['outcome'] != 'home' or second['after_round']:
        its = ctx.tree()
        p = restore.restore_page(its)
        second['title'] = its[p].get('title') if p is not None else None
    ok, msg = safety.judge_second_start(second)
    later = Check('s21.later', ok, msg)
    if not ok:
        later.evidence = ctx.save_evidence('s21-later', screenshot=False)
    return [step, later,
            Check('s21.first', True, f'the first start ended on {first}; Google Drive row: {cloud}', diagnostic=True)]
