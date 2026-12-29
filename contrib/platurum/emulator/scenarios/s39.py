"""S39 open-wallet-password (inventory §4, P1, row open-wallet-password; BR-820): a wrong password is refused and the dialog
stays; the right one opens the wallet, each with ONE press of «Unlock» while the keyboard is up. The press lasts PRESS_MS, as a
person's: the zone above the keyboard waits 200 ms before it moves anything (M3KeyboardZone), a tap of no length is over by then.

W1 is encrypted. The app is started; the dialog «Open Wallet»; six wrong digits typed, the keyboard shown (Android's word), one
press; then the right digits typed in the same dialog, the keyboard shown, one press.
Expected values: the texts of the inventory; the right password is the stand's, the wrong one is six other digits.
Named checks:
  s39.refused ← faults s39-error-silent [qml] (OpenWalletDialog says nothing: the inventory's fault), s39-press-lost [qml] (the
                keyboard closes under the finger and the button moves away from it: the defect of BR-427):
                «Invalid Password» in the dialog, which is still open, and no Home;
  s39.opens   ← fault s39-old-text-again [qml] (after a refusal the dialog sends the text of the first try again): Home,
                the dialog gone, and the app's log loads the wallet.
Not seen here: biometrics, several wallets with other passwords, the password asked again inside the app, the letters of a
password (digits only: BR-59).
"""
import time

from emutest import daily
from emutest.device import HarnessError, center, find
from emutest.runner import Check, open_wallet_dialog

ID = 'S39'
TITLE = 'open-wallet-password'
BOOTS = True                # the scenario starts the app itself (an overlay is applied before it)
FAULTS = {'s39-error-silent': 's39.refused', 's39-press-lost': 's39.refused', 's39-old-text-again': 's39.opens'}
STIMULI = ()
WRONG = '246802'
INVALID = 'Invalid Password'
REFUSED_S = 20
OPENS_S = 90
PRESS_MS = 400              # longer than the zone's pause and growth (250 ms), shorter than a press-and-hold (800)


def look(its) -> dict:
    """what a person sees after a press: the dialog, its words, Home"""
    return {'dialog': open_wallet_dialog(its) is not None, 'invalid': INVALID in daily.shown(its),
            'home': bool(find(its, name='homePartOnchain')) and open_wallet_dialog(its) is None}


def told(seen: dict) -> str:
    """a look in signs: words of a dictionary in a row would be masked as a seed (redact.py)"""
    return ', '.join(f'{k} {"+" if v else "-"}' for k, v in seen.items())


def judge_refused(seen: dict):
    want = {'dialog': True, 'invalid': True, 'home': False}
    return seen == want, f'after one press with a wrong password: {told(seen)}; expected: {told(want)}'


def judge_opens(seen: dict, loaded: bool):
    want = {'dialog': False, 'invalid': False, 'home': True}
    return seen == want and loaded, (f'after one press with the right password: {told(seen)}; expected: {told(want)}; the wallet '
                                     f'{"" if loaded else "not "}opened by the app\'s log')


def type_digits(ctx, digits: str):
    """the dialog's field emptied, the digits typed: the masked text as long as they are, the keyboard up"""
    for _ in range(3):
        its = ctx.stable_dialog()
        f = ctx.password_field(its) if its is not None else None
        if f is None:
            raise HarnessError(f'{ID}: the «Open Wallet» dialog has no password field')
        ctx.tap_item(its[f])
        time.sleep(0.8)
        daily.empty_field(ctx)
        ctx.dev.input_text(digits)
        time.sleep(0.8)
        its = ctx.tree()
        f = ctx.password_field(its)
        if f is not None and len(its[f].get('displayText') or '') == len(digits):
            break
    else:
        raise HarnessError(f'{ID}: the field never held {len(digits)} characters')
    if not daily.keyboard_up(ctx):
        raise HarnessError(f'{ID}: the keyboard is not up after the typing')


def press_once(ctx):
    if ctx.stable_dialog() is None:
        raise HarnessError(f'{ID}: the dialog is gone before the press')
    unlock, on = daily.still_button(ctx, 'Unlock')
    if not on:
        raise HarnessError(f'{ID}: «Unlock» is off with a password typed')
    if not daily.keyboard_up(ctx):
        raise HarnessError(f'{ID}: the keyboard went down before the press')
    x, y = (int(round(v)) for v in ctx.mapper.physical(*center(unlock)))
    ctx.dev.shell(f'input swipe {x} {y} {x} {y} {PRESS_MS}')


def wait_look(ctx, done, bound) -> dict:
    ctx.wait_for(lambda its: done(look(its)) or None, bound, step=0.5)
    time.sleep(1)
    return look(ctx.tree())


def run(ctx):
    if ctx.mapper is None:
        ctx.boot()                            # the session's calibration of a tap
    py = [ctx.faults[f]['target'] for f in ctx.options.get('overlaid', []) if ctx.faults[f]['layer'] == 'py']
    ctx.start_app(py)
    if not ctx.wait_for(lambda its: open_wallet_dialog(its) is not None or None, 90):
        raise HarnessError(f'{ID}: no «Open Wallet» dialog in 90 s')
    type_digits(ctx, WRONG)
    press_once(ctx)
    refused = Check('s39.refused', *judge_refused(wait_look(ctx, lambda s: s['invalid'] or s['home'], REFUSED_S)))
    if not refused.ok:
        refused.evidence = ctx.save_evidence('s39-refused')
    sizes = ctx.dev.app_log_sizes()
    type_digits(ctx, ctx.stand.password)
    press_once(ctx)
    seen = wait_look(ctx, lambda s: s['home'], OPENS_S)
    loaded = any('_on_backend_wallet_loaded' in line for line in ctx.dev.app_log_since(sizes))
    opens = Check('s39.opens', *judge_opens(seen, loaded))
    if opens.ok:
        ctx.unlocked = True
        ctx.check_wallet_path()
    else:
        opens.evidence = ctx.save_evidence('s39-opens')
    return [refused, opens]
