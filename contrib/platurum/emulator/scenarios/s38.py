"""S38 pay-no-amount-typed (inventory §4 Б, P1, row ln-pay-no-amount-typed; BR-820): an invoice that names no amount: the person
types it, and exactly that much is paid, once.

Stand Ф1, the live gate first. B's request without an amount by a `lightning:` intent → the invoice page asks «Enter the amount
you want to send»; «Pay...» is off, and a finger on it does nothing; 30000 typed (digits by adb: they arrive whole) → «Pay...» is
on → pressed once, «Pay lightning invoice?» Yes → «Paid!», «Done».
Expected values: 30 000 is what the harness typed; what B got is read of B alone: its request «Paid», one entry of its Lightning
history under the invoice's payment hash, of 30 000 000 msat, and its side of the channel +30 000 sat.
Named checks:
  s38.pay_off ← fault s38-empty-is-one [qml] (M3AmountField reads an empty field as 1 sat: an amount nobody typed);
  s38.pay_on  ← fault s38-amount-kept [qml] (M3AmountField does not hand the typed amount out — the inventory's fault, one step
                earlier: InvoicePage.qml is another track's): after the typing «Pay...» is on;
  s38.b.paid  ← fault s38-one-sat-more [py] (qewallet.pay_lightning_invoice pays 1 sat more than was typed).
Not seen here: «Max», the fiat field, an amount above «Can send», a second try of a failed payment (BR-389).
"""
import time

from emutest import away, br31, daily
from emutest.device import PKG, HarnessError
from emutest.peer import PR_PAID
from emutest.runner import Check

ID = 'S38'
TITLE = 'pay-no-amount-typed'
FAULTS = {'s38-empty-is-one': 's38.pay_off', 's38-amount-kept': 's38.pay_on', 's38-one-sat-more': 's38.b.paid'}
STIMULI = ()
SETTLES_B = True
SAT = 30_000
MSAT = 30_000_000
MEMO = 's38 xqz'            # no BIP39 word (a seed word on a screen is a verdict error)
ASKS = 'Enter the amount you want to send'
CONFIRM = 'Pay lightning invoice?'
PAID_S = 40


def judge_off(on: bool, asked: bool):
    """before anything is typed: «Pay...» on?, the payment's question after a finger on it?"""
    bad = (['«Pay...» is on with no amount typed'] if on else []) + (['a finger on it opened the payment'] if asked else [])
    return not bad, '; '.join(bad)


def judge_on(on: bool, field: str):
    return on, f'«Pay...» {"on" if on else "off"} with {field!r} in the field, expected on'


def judge_paid(status, entries: list, before: int, after: int):
    """B's request status, the msat of each entry of its history under the invoice's hash, its side before and after"""
    ok = status == PR_PAID and entries == [MSAT] and after - before == SAT
    return ok, (f'B: status {status} (paid is {PR_PAID}), received {entries} msat, expected once {MSAT}; its side '
                f'{before} → {after}, expected +{SAT}')


def amount_field(its):
    """the bitcoin field of the amount pair: the first text field of the page (S27)"""
    return next((i for i, it in enumerate(its) if 'TextField' in it.get('class', '') and it.get('opacity', 1) > 0.01), None)


def typed(its) -> str:
    i = amount_field(its)
    return '' if i is None else br31.normalize(its[i].get('displayText') or its[i].get('text') or '')


def asks_to_pay(its) -> bool:
    return CONFIRM in daily.shown(its) or CONFIRM in away.open_popups(its)


def run(ctx):
    b = ctx.stand.b
    ctx.ensure_home()
    ctx.ln_gate()
    before = b.balance_sat()
    req = b.add_request('0', memo=MEMO)
    bolt11, key = req['lightning_invoice'], req['request_id']
    ctx.dev.shell(f"am start -a android.intent.action.VIEW -d 'lightning:{bolt11}' {PKG}")
    if not ctx.wait_for(lambda its: (amount_field(its) is not None and daily.buttons(its, 'Pay...')) or None, 30):
        raise HarnessError(f'{ID}: no invoice page with an amount field and «Pay...» after the intent')
    pay, on = daily.still_button(ctx, 'Pay...')
    asks = ASKS in daily.shown(ctx.tree())
    ctx.tap_item(pay)
    time.sleep(2)
    its = ctx.tree()
    asked = asks_to_pay(its)
    off = Check('s38.pay_off', *judge_off(on, asked))
    checks = [off, Check('s38.asks', asks, f'«{ASKS}» {"" if asks else "not "}on the page', diagnostic=True)]
    if not off.ok:
        off.evidence = ctx.save_evidence('s38-pay-off')
    if asked:
        ctx.dev.keyevent('4')                 # the question an empty field opened: closed, the rest is walked as it is
        time.sleep(1)
        its = ctx.tree()
    i = amount_field(its)
    if i is None:
        raise HarnessError(f'{ID}: the amount field is gone before the typing')
    ctx.tap_item(its[i])
    time.sleep(0.8)
    daily.empty_field(ctx)                    # a field nobody typed into is empty; under a fault it may not be
    ctx.dev.input_text(str(SAT))
    time.sleep(0.8)
    got = typed(ctx.tree())
    if got.replace(' ', '') != str(SAT):
        raise HarnessError(f'{ID}: the field holds {got!r} after {SAT} typed')
    pay, on = daily.still_button(ctx, 'Pay...')
    pressable = Check('s38.pay_on', *judge_on(on, got))
    checks.append(pressable)
    if not on:
        pressable.evidence = ctx.save_evidence('s38-pay-on')
        ctx.dev.keyevent('4')                 # the keyboard
        away.back_home(ctx)
        checks.append(Check('s38.b.paid', False, 'nothing to press: «Pay...» is off', kind='missing'))
        return checks
    ctx.tap_item(pay)
    if not ctx.wait_for(lambda its: asks_to_pay(its) or None, 15, step=0.5):
        raise HarnessError(f'{ID}: no «{CONFIRM}» after «Pay...»')
    time.sleep(0.5)
    yes, _on = daily.still_button(ctx, 'Yes')
    ctx.tap_item(yes)
    page = bool(ctx.wait_for(lambda its: ('Paid!' in daily.shown(its) and daily.buttons(its, 'Done')) or None, PAID_S))
    status = b.request(key)['status']
    after = b.balance_sat()
    entries = [int(x['amount_msat']) for x in b.call('lightning_history') if x.get('payment_hash') == req['rhash']]
    paid = Check('s38.b.paid', *judge_paid(status, entries, before, after))
    if not paid.ok:
        paid.evidence = ctx.save_evidence('s38-paid')
    checks += [paid, Check('s38.page', page, f'«Paid!» with «Done» {"" if page else "not "}there', diagnostic=True)]
    away.back_home(ctx)
    return checks
