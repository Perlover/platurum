"""S6 onchain-send-confirmtx (inventory §4 Г, P1; brief acceptance 1–3; critic §2c): an on-chain payment request opened
by an intent is paid through ConfirmTx — and the transaction pays the payee exactly the amount asked, at the fee rate set.

Stand Ф0: the payee is a new address of bitcoind's miner wallet (plan v2 §0 F11: the oracle is bitcoind, the payee
does not matter). The fee rate: 5 sat/vB from the provisioned config (`fee_policy.default = feerate:5000`, D9').
Path: `am start -a VIEW -d bitcoin:<payee>?amount=0.0005` → the invoice page → Pay... → ConfirmTx («Confirm Payment»)
→ its Pay... → «Sign and send on-chain transaction?» Yes → «Payment sent.» Ok (measured on the device, 06.12).
Expected values from bitcoind (D4): exactly one new transaction in the mempool, and its output to the payee is 0.0005 BTC
= 50 000 sat — the amount of the request the stand made.
Named check (D3): s6.chain.output_to_payee ← fault s6-finalizer-half [py] (qetxfinalizer.py: the transaction built with
half the amount; ConfirmTx still shows 50 000). bitcoind answering with another value is an assertion (D13).
Diagnostics: the fee rate by bitcoind (fee / vsize) in [5; 5.5) sat/vB; ConfirmTx showed «50 000»; s6.notices (BR-656,
track pay-notice: a measurement, not a verdict) — the snackbar texts seen from «Yes» until NOTICE_AFTER_OK_S s after
«Payment sent.» Ok, with the buttons each lay over and whether a dialog was open then.
"""
import time
from decimal import Decimal

from emutest import br31
from emutest import away
from emutest.away import back_home, tap_text, texts
from emutest.device import PKG, HarnessError, find
from emutest.runner import Check
from emutest.stand import btc_to_sat, rpc

ID = 'S6'
TITLE = 'onchain-send-confirmtx'
FAULTS = {'s6-finalizer-half': 's6.chain.output_to_payee'}
STIMULI = ()
AMOUNT_BTC = Decimal('0.0005')
AMOUNT_SAT = 50_000
WAIT_TX_S = 45
NOTICE_AFTER_OK_S = 6.0          # s the screen is watched after «Payment sent.» Ok (a snackbar lasts 5 s)


def mine(n=1):
    rpc('generatetoaddress', n, rpc('getnewaddress', wallet='miner'))


def judge(new, paid) -> Check:
    """new: the txids bitcoind's mempool gained; paid: the values (sat) of their outputs to the payee"""
    ok = len(new) == 1 and paid == [AMOUNT_SAT]
    return Check('s6.chain.output_to_payee', ok, '' if ok else
                 f'expected one new transaction paying the payee {AMOUNT_SAT} sat; got {len(new)} new, paying the '
                 f'payee {paid}')


def notices(its) -> list:
    """BR-656: the snackbars on the screen (NotificationPopup: an item of the window, its text an M3Text on
    m3.inverseSurface; told by their texts: «New transaction…» of TxNotifier, «Payment succeeded»), each with the
    enabled buttons it lies over and whether a dialog is open"""
    def over(a, b):
        return a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3]
    out = []
    for it in its:
        text = it.get('text') or ''
        if not (text.startswith('New transaction') or text == 'Payment succeeded'):
            continue
        under = [b.get('text') or b.get('name') or b.get('class') for b in its
                 if 'Button' in b.get('class', '') and b.get('enabled', True) and over(it['rect'], b['rect'])]
        out.append((text, under, bool(away.open_popups(its))))
    return out


def run(ctx):
    ctx.ensure_home()
    if rpc('getrawmempool'):
        mine()
        time.sleep(5)
    payee = rpc('getnewaddress', wallet='miner')
    before = set(rpc('getrawmempool'))
    ctx.dev.shell(f"am start -a android.intent.action.VIEW -d 'bitcoin:{payee}?amount={AMOUNT_BTC}' {PKG}")
    if not ctx.wait_for(lambda its: find(its, text='Pay...') or None, 30):
        raise HarnessError('S6: no invoice page with «Pay...» after the intent')
    tap_text(ctx, 'Pay...')
    if not ctx.wait_for(lambda its: find(its, text='Confirm Payment') and find(its, text='Fee') or None, 20):
        raise HarnessError('S6: no ConfirmTx dialog («Confirm Payment», «Fee») after Pay...')
    shown = [br31.normalize(t) for t in texts(ctx.tree())]
    checks = [Check('s6.confirmtx.amount', br31.format_sat(AMOUNT_SAT) in shown,
                    '' if br31.format_sat(AMOUNT_SAT) in shown else f'ConfirmTx shows no «50 000»: {shown[:40]}',
                    diagnostic=True)]
    tap_text(ctx, 'Pay...')                     # ConfirmTx's own button: the last «Pay...» of the tree
    tap_text(ctx, 'Yes')                        # «Sign and send on-chain transaction?»
    t0 = time.time()
    new = []
    seen = []
    while time.time() - t0 < WAIT_TX_S:
        seen += [n for n in notices(ctx.tree()) if n not in seen]
        new = [t for t in rpc('getrawmempool') if t not in before]
        if new:
            time.sleep(2)
            new = [t for t in rpc('getrawmempool') if t not in before]
            break
        time.sleep(1)
    if not new:
        checks.insert(0, Check('s6.chain.output_to_payee', False, f'no new transaction in bitcoind\'s mempool within '
                                                                  f'{WAIT_TX_S} s of Pay', kind='timeout'))
        return checks
    paid = []
    for t in new:
        tx = rpc('getrawtransaction', t, True)
        paid += [btc_to_sat(o['value']) for o in tx['vout'] if o['scriptPubKey'].get('address') == payee]
    c = judge(new, paid)
    if not c.ok:
        c.evidence = ctx.save_evidence('s6-sent')
    checks.insert(0, c)
    e = rpc('getmempoolentry', new[0])
    rate = Decimal(str(e['fees']['base'])) * 100_000_000 / Decimal(e['vsize'])
    checks.append(Check('s6.chain.feerate', Decimal(5) <= rate < Decimal('5.5'),
                        f'{rate:.3f} sat/vB (fee {btc_to_sat(e["fees"]["base"])} sat, vsize {e["vsize"]})',
                        diagnostic=True))
    mine()
    if ctx.wait_for(lambda its: (seen.extend(n for n in notices(its) if n not in seen)
                                 or find(its, text='Payment sent.')) or None, 10):
        tap_text(ctx, 'Ok')
        t1 = time.time()
        while time.time() - t1 < NOTICE_AFTER_OK_S:
            seen += [n for n in notices(ctx.tree()) if n not in seen]
            time.sleep(0.3)
    checks.append(Check('s6.notices', True, f'snackbars seen (text, buttons under it, a dialog open): {seen}',
                        diagnostic=True))
    back_home(ctx)
    return checks
