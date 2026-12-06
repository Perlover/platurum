"""S5 onchain-receive-arrives (inventory §4 Г, P1; brief acceptance 1–3; plan v2 D7'): an incoming on-chain payment
reaches Home's «Recent» while Home stays shown — unconfirmed at once, its amount exact; one block later, confirmed.

Stand Ф0: the stand's miner pays W1's receiving address of index 1 (stand.sh funds only index 0) `0.00123456` BTC.
Expected values from the stand (D4): «+123 456», because the stand sent 0.00123456 BTC, on the newest row and that row
unconfirmed (plan v1 §3: an earlier run's «+123 456» — the baseline's, confirmed by then, on top after the fault's
restart — must not pass: measured, the first proof on 06.12 was a survivor by exactly that); after one block, Home's
on-chain amount = bitcoind's confirmed sum of W1 before + 123 456 (BR-31's format).
The read (D7', E8): Home is shown and initialized before `sendtoaddress`, and nothing touches the app until the read —
no navigation (HomeTab.qml visibility refresh), no boot or restart (wallet load, creation), no tx signed or saved by the
app (qewallet.py:1167, :1233), no Lightning event (qetransactionlistmodel.py:140-151): the model's refresh on
`wallet_updated` (:136) is the only path left, and the fault removes it.
Named check (D3): s5.home.recent.unconfirmed ← fault s5-history-no-refresh [py]. The tree answering without that row is
an assertion (D13).
Diagnostic: after one block Home's on-chain amount.
"""
import time
from decimal import Decimal

from emutest import br31
from emutest.device import HarnessError, find, subtree
from emutest.runner import Check
from emutest.stand import btc_to_sat, rpc

ID = 'S5'
TITLE = 'onchain-receive-arrives'
FAULTS = {'s5-history-no-refresh': 's5.home.recent.unconfirmed'}
STIMULI = ()
AMOUNT_BTC = Decimal('0.00123456')
WANT = '+' + br31.format_sat(123_456)
READ_S = 10
DELEGATE = 'M3HistoryDelegate'


def recent_rows(its):
    """the rows of Home's «Recent» list, top first: [(amount text, all texts of the row)]"""
    rows = []
    for i in find(its, cls=DELEGATE):
        ts = [br31.normalize(x.get('text') or '') for x in subtree(its, i) if x.get('text')]
        amounts = [t for t in ts if t.replace(' ', '').lstrip('+-').isdigit() and (t.startswith('+') or t.startswith('-'))]
        rows.append((amounts[0] if amounts else '', ts))
    return rows


def judge(rows, txid='') -> Check:
    """the named check from Home's Recent rows, top first: the newest row «+123 456» (the stand's 0.00123456 BTC) and
    unconfirmed (its state text starts «Unconfirmed», as the app shows a transaction with no block)"""
    top = rows[0] if rows else ('', [])
    unconfirmed = any(t.startswith('Unconfirmed') for t in top[1])
    ok = top[0] == WANT and unconfirmed
    return Check('s5.home.recent.unconfirmed', ok, '' if ok else
                 f'expected Home\'s newest Recent row «{WANT}», unconfirmed, within {READ_S} s of bitcoind accepting '
                 f'{txid[:12]}…; got «{top[0]}» {"unconfirmed" if unconfirmed else "not unconfirmed"} '
                 f'(rows: {[r[0] for r in rows[:3]]}; the top row\'s texts: {top[1]})')


def run(ctx):
    ctx.ensure_home()
    if not ctx.wait_for(lambda its: find(its, name='homePartOnchain') or None, 30):
        raise HarnessError('S5: Home is not shown')
    if rpc('getrawmempool'):
        rpc('generatetoaddress', 1, rpc('getnewaddress', wallet='miner'))
        time.sleep(5)
    before = btc_to_sat(ctx.stand.w1_confirmed_btc())
    addr = ctx.stand.addresses[1]
    txid = rpc('sendtoaddress', addr, str(AMOUNT_BTC), wallet='miner')
    t0 = time.time()
    rows = []
    while time.time() - t0 < READ_S:
        rows = recent_rows(ctx.tree())
        if judge(rows).ok:
            break
        time.sleep(0.5)
    c = judge(rows, txid)
    if not c.ok:
        c.evidence = ctx.save_evidence('s5-home')
    checks = [c]
    rpc('generatetoaddress', 1, rpc('getnewaddress', wallet='miner'))
    want = br31.format_sat(before + btc_to_sat(AMOUNT_BTC))
    got = None
    t0 = time.time()
    while time.time() - t0 < 30:
        its = ctx.tree()
        idx = find(its, name='homePartOnchain')
        got = [br31.normalize(x.get('text') or '') for x in subtree(its, idx[0])] if idx else []
        if want in got:
            break
        time.sleep(1)
    checks.append(Check('s5.home.onchain_after_block', want in (got or []),
                        '' if want in (got or []) else f'expected «{want}» on Home, got {got}', diagnostic=True))
    return checks
