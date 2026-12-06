"""S1 harness-boot-home (inventory §4 А, P1; brief acceptance 1): the emulator build starts on the stand, W1 unlocks,
and Home shows the on-chain balance the stand funded.

Stand Ф0 + Ф1: bitcoind's miner sent W1 0.025 BTC, 6 blocks; then W1 opened a channel of 0.02 BTC to B (BR-459, plan v1
D1). Expected: W1's confirmed UTXO sum by bitcoind's `scantxoutset` over W1's receiving and change addresses (the
stand, not the app), formatted by BR-31's rule typed in emutest/br31.py, unit «sat». That sum must be what the stand
left W1 — the funding less the channel and the funding transaction's fee, the fee read from bitcoind
(Stand.w1_floor_sat) — before Home is read: a stand that funded nothing would expect «0» and pass on an empty wallet —
a harness error instead (review round 1 R10). S1 runs first (entry.sh orders the scenarios): S5/S6 move W1's coins.
Named check (D3): s1.home.onchain.amount ← fault s1-balance-div10 (a Python fault, brief D2).
Diagnostics: the unit, the main loop line in the app's log.
"""
import time

from emutest import br31
from emutest.device import HarnessError, find, subtree
from emutest.runner import Check

ID = 'S1'
TITLE = 'harness-boot-home'
BOOTS = True          # the scenario starts the app itself (an overlay is applied before it)
FAULTS = {'s1-balance-div10': 's1.home.onchain.amount'}
STIMULI = ()
WAIT_S = 90


def part_texts(ctx):
    its = ctx.tree()
    idx = find(its, name='homePartOnchain')
    if not idx:
        return None
    return [it.get('text', '') for it in subtree(its, idx[0]) if it.get('text')]


def run(ctx):
    sat = br31.btc_to_sat(ctx.stand.w1_confirmed_btc())
    floor = ctx.stand.w1_floor_sat()
    if sat != floor or sat <= 0:
        raise HarnessError(f'S1: bitcoind holds {sat} sat confirmed for W1, the stand left it {floor} (stand.sh: '
                           f'funding − channel − fee): no floor to read Home against')
    py = [ctx.faults[f]['target'] for f in ctx.options.get('overlaid', []) if ctx.faults[f]['layer'] == 'py']
    ctx.boot(py_targets=py)
    want = br31.format_sat(sat)
    checks = []
    t0 = time.time()
    texts = None
    while time.time() - t0 < WAIT_S:
        texts = part_texts(ctx)
        if texts and want in [br31.normalize(t) for t in texts]:
            break
        time.sleep(2)
    if texts is None:
        c = Check('s1.home.onchain.amount', False, 'the on-chain part of Home (homePartOnchain) is not on screen', kind='missing')
    else:
        shown = [br31.normalize(t) for t in texts]
        amounts = [t for t in shown if t and t.replace(' ', '').isdigit()]
        ok = want in shown
        c = Check('s1.home.onchain.amount', ok,
                  '' if ok else f"expected '{want}' (stand: {sat} sat), got '{amounts[0] if amounts else ''}'"
                                f' (texts of the part: {shown})')
    if not c.ok:
        c.evidence = ctx.save_evidence('s1-home')
    checks.append(c)
    shown = [br31.normalize(t) for t in (texts or [])]
    checks.append(Check('s1.home.onchain.unit', 'sat' in shown,
                        '' if 'sat' in shown else f'no unit «sat» in the part: {shown}', diagnostic=True))
    log = '\n'.join(ctx.dev.app_log(ctx.dev.pid() or 0))
    checks.append(Check('s1.app.main_loop', 'Entering main loop' in log,
                        '' if 'Entering main loop' in log else 'no «Entering main loop» in the app log', diagnostic=True))
    return checks
