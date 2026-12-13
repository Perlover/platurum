"""S22 restore-justice-old-state (inventory §4 В, P1, row restore-justice-old-state; BR-297; track emu-restore, plan v3): a
wallet restored on a new phone from its words and the newest backup file punishes a node that publishes a revoked state
of a restored channel.

Stand Ф6 + Ф7 (emutest/restore.py): the old phone's copies kept once per session; the new phone restored from the seed;
on the restore step «Open a backup file» → DocumentsUI → copy B (the newest: every channel, each with its state record) →
«N channel(s) in the backup» → «Close» → Home. One Ci per run — the first whose funding bitcoind still holds unspent
(safety.choose_ci): bitcoind broadcasts that Ci's revoked commitment (f6.json, as S12), one block; the app in front takes
the revoked to_local with the secret of the saved state (lnchannel.ChannelBackup.revoked_ctx_sweep); within JUSTICE_S
a transaction spends it, one block.
Named check: s22.chain.justice ← fault s22-no-justice [py] (ChannelBackup.create_sweeptxs_for_their_ctx adds no justice):
bitcoind — the to_local output of the revoked state is spent by a confirmed transaction whose every output is W1's
(`w1watch`, safety.judge_penalty, as S12).
Diagnostics: the import's title and rows; the app log's `to_local_for_revoked_ctx` lines.
"""
import time

from emutest import restore, safety
from emutest.device import HarnessError
from emutest.runner import Check
from emutest.stand import rpc

ID = 'S22'
TITLE = 'restore-justice-old-state'
BOOTS = True
F7 = True
FAULTS = {'s22-no-justice': 's22.chain.justice'}
STIMULI = ()
JUSTICE_S = 180


def run(ctx):
    st = ctx.stand
    restore.new_phone(ctx)
    imp = restore.import_copies(ctx, ['b'])
    e = safety.choose_ci(st.f6, restore.funding_unspent)
    if e is None:
        raise HarnessError('S22: every Ф6 channel is spent already (five runs per session at most)')
    txid = rpc('sendrawtransaction', e['ctx_hex'])
    if txid != e['ctx_txid']:
        raise HarnessError(f'S22: bitcoind took the revoked state as {txid}, the stand recorded {e["ctx_txid"]}')
    restore.mine(1)
    outpoint = f'{e["ctx_txid"]}:{e["to_local_vout"]}'
    t0 = time.time()
    while restore.spender(outpoint) is None and time.time() - t0 < JUSTICE_S:
        time.sleep(2)
    waited = round(time.time() - t0)
    restore.mine(1)
    read = restore.sweep_read(outpoint)
    ok, msg = safety.judge_penalty(read['spender'], read['outputs_ismine'], outpoint)
    c = Check('s22.chain.justice', ok, msg)
    if not ok:
        c.evidence = ctx.save_evidence('s22-justice', screenshot=False)
    log = ctx.dev.app_log_since({})
    lines = sum('to_local_for_revoked_ctx' in l for l in log)
    return [c, Check('s22.channel', True, f'C{e["i"]} at {e["channel_point"]}; spent after {waited} s', diagnostic=True),
            Check('s22.import', True, f'{imp}', diagnostic=True),
            Check('s22.log', True, f'{lines} app log line(s) with to_local_for_revoked_ctx', diagnostic=True)]
