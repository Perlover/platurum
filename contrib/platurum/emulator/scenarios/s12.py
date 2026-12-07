"""S12 watch-breach-app-killed (inventory §4 В, P1; BR-135; brief acceptance 1–3; plan v2 D1, D2 + checks E1, E2, E4,
E9, E10, recheck E13, E14, E16, the predicted break): while the app is dead, a peer publishes a REVOKED state of its
channel; the background check (job 7615, run in `:channelwatch`) punishes it, and tells the person.

Stand Ф6 (stand.sh): peers C1–C5, one channel each with W1; for each, the stand took Ci's commitment and then revoked it
by Ci's payment to W1 (f6.json: hex, txid, the to_local output and its value). One run spends one Ci — the first whose
funding bitcoind still holds unspent (baseline C1, the faults' runs and their green-after C2–C5).
Order (plan v2, mechanics row S12): Home (W1 open: its StoreFiller signs the penalties) → the store's row for that state
(diagnostic, E4) → `s12.job.scheduled` (an assertion; red ends the run before a Ci is spent, E9) → HOME, no hold → the
app's processes SIGKILLed (what lmkd sends; `force-stop` would cancel the job), their pids registered as the harness's
(E2) → no process of the package → the device clock → bitcoind broadcasts the revoked state, one block → electrumx lists
it in the funding's history → `cmd jobscheduler run -f` → the `:channelwatch` process logs `done:` (E13) → the job host
ran the background path only (E1: «starting the background process», `channels checked:`/`done:` from the
`:channelwatch` pid, no app log of the host pid; the host pid registered, E14) → the shade → one block → bitcoind.
Named checks:
  s12.chain.penalty ← fault s12-no-penalty [py] (channel_watch.check broadcasts nothing): bitcoind — the to_local
                      output of the revoked state is spent by a confirmed transaction whose every output is W1's
                      (`ismine` in w1watch, the descriptor of the pinned tpub);
  s12.notif.breach  ← fault s12-no-notify [py] (post_penalty_notification posts nothing): `dumpsys notification` —
                      one id 3 of the package with the inventory's text, `when` ≥ the device clock read before `run -f`.
Diagnostics (E10: not per-run evidence): «K penalties broadcast», «posted: …», the store row, the job state, the fault's
marker lines in `:channelwatch`, B's Ф1 channel after the run.
"""
import os
import sqlite3
import time

from emutest import away, safety
from emutest.device import DATA_DIR, PKG, HarnessError
from emutest.runner import Check
from emutest.stand import rpc

ID = 'S12'
TITLE = 'watch-breach-app-killed'
FAULTS = {'s12-no-penalty': 's12.chain.penalty', 's12-no-notify': 's12.notif.breach'}
STIMULI = ()
STORE = f'{DATA_DIR}/channel_watch.sqlite'   # measured on the device (P7 session): the user dir, not regtest/
STORE_WAIT_S = 60
SYNC_S = 60
DONE_S = 300                  # the job's own bound (DEFAULT_TIMEOUT 240 s) and the process's start


def funding_unspent(point: str) -> bool:
    txid, n = point.split(':')
    return rpc('gettxout', txid, int(n), True) is not None


def mine(n=1):
    rpc('generatetoaddress', n, rpc('getnewaddress', wallet='miner'))


def store_rows(ctx, e) -> int:
    """the penalty rows the app's store holds for this run's revoked state (hint = the txid's first 16 bytes,
    channel_watch.hint_for_txid), read from a copy taken while no rollback journal exists (E4); a torn or unreadable copy
    after three tries is a harness error"""
    local = os.path.join(ctx.raw, 's12-store.sqlite')
    for _ in range(3):
        if ctx.dev.exists(STORE + '-journal'):
            time.sleep(1)
            continue
        data = ctx.dev.get(STORE)
        if data is None:
            return 0
        if ctx.dev.exists(STORE + '-journal'):
            time.sleep(1)
            continue
        with open(local, 'wb') as f:
            f.write(data)
        try:
            con = sqlite3.connect(f'file:{local}?mode=ro&immutable=1', uri=True)
            try:
                return con.execute('SELECT count(*) FROM penalties WHERE hint=? AND funding_outpoint=?',
                                   (bytes.fromhex(e['ctx_txid'])[:16], e['channel_point'])).fetchone()[0]
            finally:
                con.close()
        except sqlite3.Error:
            time.sleep(1)
    raise HarnessError('S12: the store of penalties could not be copied whole (journal present or a torn copy)')


def pids(ctx):
    out = {}
    for name in (PKG, safety.WATCH_PROC):
        got = ctx.dev.shell(f'pidof {name}', check=False).split()
        out[name] = [int(p) for p in got if p.isdigit()]
    return out


def kill_all(ctx):
    """SIGKILL of every process of the package through run-as (the app's own uid); the pids registered first as the
    harness's (E2: their «has died» is not a crash)"""
    alive = [p for ps in pids(ctx).values() for p in ps]
    if not alive:
        raise HarnessError('S12: no process of the app to kill (it should be alive, in the background)')
    ctx.dev.stopped_pids.update(alive)
    ctx.dev.runas('kill -9 ' + ' '.join(str(p) for p in alive), check=False)
    for _ in range(25):
        if not any(pids(ctx).values()):
            return alive
        time.sleep(0.2)
    raise HarnessError(f'S12: a process of the app outlived its SIGKILL: {pids(ctx)}')


def server_knows(e) -> bool:
    """electrumx lists the revoked state in the history of the channel's funding output (what the job asks)"""
    txid, n = e['channel_point'].split(':')
    spk = rpc('getrawtransaction', txid, True)['vout'][int(n)]['scriptPubKey']['hex']
    hist = safety.electrum_call('blockchain.scripthash.get_history', [safety.scripthash(spk)])
    return any(h['tx_hash'] == e['ctx_txid'] for h in hist)


def penalty_check(e):
    outpoint = f'{e["ctx_txid"]}:{e["to_local_vout"]}'
    got = rpc('gettxspendingprevout', [{'txid': e['ctx_txid'], 'vout': e['to_local_vout']}])
    spender_txid = got[0].get('spendingtxid') if got else None
    spender, mine_map = None, []
    if spender_txid:
        spender = rpc('getrawtransaction', spender_txid, True)
        for o in spender['vout']:
            a = o['scriptPubKey'].get('address')
            mine_map.append((a, bool(a) and ctx_ismine(a)))
    ok, msg = safety.judge_penalty(spender, mine_map, outpoint)
    return Check('s12.chain.penalty', ok, msg)


def ctx_ismine(address) -> bool:
    return bool(rpc('getaddressinfo', address, wallet='w1watch')['ismine'])


def run(ctx):
    st = ctx.stand
    checks = []
    ctx.ensure_home()
    e = safety.choose_ci(st.f6, funding_unspent)
    if e is None:
        raise HarnessError('S12: every Ф6 channel is breached already (five runs per session at most)')
    checks.append(Check('s12.channel', True, f'C{e["i"]} at {e["channel_point"]}', diagnostic=True))
    rows, t0 = 0, time.time()
    while time.time() - t0 < STORE_WAIT_S:
        rows = store_rows(ctx, e)
        if rows:
            break
        time.sleep(3)
    checks.append(Check('s12.store.row', rows > 0, f'{rows} penalty row(s) of C{e["i"]}\'s revoked state in the store',
                        diagnostic=True))
    state = safety.job_state(ctx.dev.shell(f'cmd jobscheduler get-job-state {PKG} {safety.JOB_ID}', check=False))
    ok = state != 'unknown'
    checks.append(Check('s12.job.scheduled', ok, f'job {safety.JOB_ID}: {state}'))
    if not ok:
        return checks                               # E9: red before a Ci is spent
    away.back_home(ctx)
    ctx.dev.keyevent('3')                           # HOME: the app in the background
    time.sleep(1)
    away.wait_no_hold(ctx)
    killed = kill_all(ctx)
    since = away.device_ms(ctx)
    txid = rpc('sendrawtransaction', e['ctx_hex'])
    if txid != e['ctx_txid']:
        raise HarnessError(f'S12: bitcoind took the revoked state as {txid}, the stand recorded {e["ctx_txid"]}')
    mine(1)
    t0 = time.time()
    while not server_knows(e):
        if time.time() - t0 > SYNC_S:
            raise HarnessError(f'S12: electrumx does not list the revoked state after {SYNC_S} s')
        time.sleep(1)
    if any(pids(ctx).values()):
        raise HarnessError(f'S12: a process of the app before the job: {pids(ctx)}')
    off = ctx.dev.logcat_offset()
    ran = ctx.dev.shell(f'cmd jobscheduler run -f {PKG} {safety.JOB_ID}', check=False).strip()
    h, t0 = {}, time.time()
    while time.time() - t0 < DONE_S:
        h = safety.job_host(ctx.dev.logcat_since(off))
        if h['host_pid']:
            ctx.dev.stopped_pids.add(h['host_pid'])     # E14: its later death (cached, or boot's stop) is not a crash
        if h['watch_pid'] and any(pid == h['watch_pid'] for pid, _ in h['done']):
            break
        time.sleep(1)
    else:
        raise HarnessError(f'S12: no `done:` from `:channelwatch` within {DONE_S} s of `run -f` ({ran!r}; {h})')
    bad = safety.background_path_problems(h)
    if h['host_pid'] and ctx.dev.runas(f'find {DATA_DIR} -name "electrum_log_*_{h["host_pid"]}.log" '
                                       f'-o -name "electrum_log_*_{h["host_pid"]}_*.log"', check=False).strip():
        bad.append(f'the job host {h["host_pid"]} started the app\'s Python (an app log of its pid)')
    if bad:
        raise HarnessError('S12: not the background path — ' + '; '.join(bad))
    notes = away.shade(ctx)                          # E13: after `done:`, never after «posted:»
    ok, msg = safety.judge_breach_notification(notes, since)
    checks.insert(0, Check('s12.notif.breach', ok, msg))
    mine(1)
    pc = penalty_check(e)
    checks.insert(0, pc)
    if not pc.ok or not ok:
        pc.evidence = ctx.save_evidence('s12-breach', screenshot=False)
    checks += [Check('s12.log.checked', True, '; '.join(m for _, m in h['checked'])[:300], diagnostic=True),
               Check('s12.killed', True, f'pids {killed} SIGKILLed; job host {h["host_pid"]}, `:channelwatch` '
                                         f'{h["watch_pid"]}; run -f: {ran[:80]}', diagnostic=True),
               Check('s12.fault_lines', True, f'{len(h["marker"])} fault marker line(s) from pids '
                                               f'{sorted({p for p, _ in h["marker"]})}', diagnostic=True)]
    ctx.boot()
    b = st.b.settled()
    checks.append(Check('s12.b_untouched', b['state'] == 'OPEN', f'B\'s Ф1 channel {b["state"]} after the run',
                        diagnostic=True))
    return checks
