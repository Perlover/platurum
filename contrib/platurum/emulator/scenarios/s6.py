"""S6 onchain-send-confirmtx (inventory §4 Г, P1; brief acceptance 1–3; critic §2c): an on-chain payment request opened
by an intent is paid through ConfirmTx — and the transaction pays the payee exactly the amount asked, at the fee rate set.

Stand Ф0: the payee is a new address of bitcoind's miner wallet (plan v2 §0 F11: the oracle is bitcoind, the payee
does not matter). The fee rate: 5 sat/vB from the provisioned config (`fee_policy.default = feerate:5000`, D9').
Path: `am start -a VIEW -d bitcoin:<payee>?amount=0.0005` → the invoice page → Pay... → ConfirmTx («Confirm Payment»)
→ its Pay... → «Sign and send on-chain transaction?» Yes → the window stays: «Transaction sent» and «Close» (BR-665, track
send-outcome: the owner's variant (б) of 19.12) → Close.
Expected values from bitcoind (D4): exactly one new transaction in the mempool, and its output to the payee is 0.0005 BTC
= 50 000 sat — the amount of the request the stand made.
Named checks (D3): s6.chain.output_to_payee ← fault s6-finalizer-half [py] (qetxfinalizer.py: the transaction built with
half the amount; ConfirmTx still shows 50 000). bitcoind answering with another value is an assertion (D13).
BR-665 (track send-outcome plan v2): s6.outcome — after the payment is in bitcoind's mempool the window «Confirm Payment» is
still open and shows «Transaction sent» with an enabled «Close» ← fault s6-no-green-line [qml] (the window's green line
never shown); s6.no_modal — no «Payment sent.» on the screen from «Yes» until
NOTICE_AFTER_CLOSE_S s after «Close» ← fault s6-payment-sent-back [qml] (PaymentFlow opens «Payment sent.» on the
finalizer's success); s6.one_notice — no snackbar «New transaction…» in the same span (the window's green line is the
payment's one notice) ← fault s6-notice-not-held [py] (TxNotifier reads no hold).
Diagnostics: the fee rate by bitcoind (fee / vsize) in [5; 5.5) sat/vB; ConfirmTx showed «50 000»; s6.notices (BR-656: the
snackbars seen, with the buttons each lay over and whether a dialog was open then); s6.after_close — Home is on top after
«Close» (where «Ok» of the old «Payment sent.» left the person: the intent's invoice page was over Home).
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
FAULTS = {'s6-finalizer-half': 's6.chain.output_to_payee', 's6-no-green-line': 's6.outcome',
          's6-payment-sent-back': 's6.no_modal', 's6-notice-not-held': 's6.one_notice'}
STIMULI = ()
AMOUNT_BTC = Decimal('0.0005')
AMOUNT_SAT = 50_000
WAIT_TX_S = 45
NOTICE_AFTER_CLOSE_S = 8.0       # s the screen is watched after «Close» (a snackbar lasts 5 s; TxNotifier's tick 0.5 s)
OUTCOME_S = 20                   # s for the window's outcome once the tx is in bitcoind's mempool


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
    modal = []

    def watch(its):
        seen.extend(n for n in notices(its) if n not in seen)
        if find(its, text='Payment sent.') and not modal:
            modal.append(round(time.time() - t0, 1))
    while time.time() - t0 < WAIT_TX_S:
        watch(ctx.tree())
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
    # BR-665: the window that sent the payment shows its outcome and stays until «Close»
    def outcome(its):
        watch(its)
        close = [i for i in find(its, text='Close') if its[i].get('enabled', True)]
        return (find(its, text='Transaction sent') and find(its, text='Confirm Payment') and close) or None
    shown = ctx.wait_for(outcome, OUTCOME_S, step=0.5)
    checks.append(Check('s6.outcome', bool(shown), '' if shown else
                        f'no open «Confirm Payment» with «Transaction sent» and an enabled «Close» within {OUTCOME_S} s '
                        f'of the tx in the mempool: {texts(ctx.tree())[:30]}'))
    t1 = time.time()
    while shown and time.time() - t1 < 3:     # the tx's own notice would come now (TxNotifier's batch): the window open
        watch(ctx.tree())
        time.sleep(0.3)
    if shown:
        tap_text(ctx, 'Close')
    mine()
    t1 = time.time()
    while time.time() - t1 < NOTICE_AFTER_CLOSE_S:
        watch(ctx.tree())
        time.sleep(0.3)
    checks.append(Check('s6.no_modal', not modal, '' if not modal else
                        f'«Payment sent.» on the screen {modal[0]} s after «Yes»'))
    own = [n for n in seen if n[0].startswith('New transaction')]
    checks.append(Check('s6.one_notice', not own, '' if not own else
                        f'a snackbar besides the window\'s green line: {own}'))
    checks.append(Check('s6.notices', True, f'snackbars seen (text, buttons under it, a dialog open): {seen}',
                        diagnostic=True))
    home = bool(find(ctx.tree(), name='homePartOnchain'))
    checks.append(Check('s6.after_close', home, '' if home else f'after «Close»: {texts(ctx.tree())[:20]}',
                        diagnostic=True))
    back_home(ctx)
    return checks
