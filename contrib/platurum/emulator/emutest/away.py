"""What S7–S9 share (BR-459, plan v2 D4', D5, D6, D13): a Lightning request made in the app, read for its bolt11, the
app left; the shade and the process sampled from Android; the app brought back.

The request is made on the real path: Home → Receive → «Create Invoice» (the amount typed as digits through adb: they
arrive whole, S4/V3) → Lightning → the request page; a tap on its QR shows the bolt11 as text (M3QRImage's
`enableToggleText`), read from the probe's tree. The bolt11 is a stimulus handed to B, never an expected value.
"""
import re
import time

from . import android
from .device import ACTIVITY, PKG, HarnessError, find, subtree

HOLD_ID = 2                          # qepaymenthold.py: the hold's notification
RECEIVED_IDS = range(100, 110)       # qeapp.py TX_NOTIFICATION_IDS (BR-161): the background posts of received payments
_BOLT11 = re.compile(r'^lnbcrt[0-9a-z]+$', re.I)   # the QR's text is upper case (measured on the device)
# main.qml onClosing: Back on Home (the stack at depth 1) opens this modal dialog; the first press anywhere outside it only
# closes it (BR-467, track keyboard-tap-104: the press S7 lost after S6 — the tree held this dialog)
CLOSE_APP = 'Close Platurum?'


def texts(its):
    return [it.get('text') or '' for it in its]


def open_popups(its) -> list:
    """the popups open over the window — each Dialog's or Popup's item (QQuickPopupItem) that is visible and not
    transparent — by their title, else their first text, in the tree's order"""
    out = []
    for i, it in enumerate(its):
        if 'QQuickPopupItem' not in it.get('class', '') or it.get('opacity', 1) <= 0.01:
            continue
        own = [x.get('text') for x in [it] + subtree(its, i) if x.get('text')]
        out.append(it.get('title') or (own[0] if own else ''))
    return out


def dismiss_close_app(ctx, bound=10.0) -> bool:
    """a «Close Platurum?» left open is answered «No» (its own button, inside the popup); True when one was. Counted in
    the session's measurements (`close_app_dismissed`): a harness step that pressed Back on Home"""
    its = ctx.tree()
    pops = [i for i, it in enumerate(its) if 'QQuickPopupItem' in it.get('class', '')
            and it.get('opacity', 1) > 0.01 and CLOSE_APP in open_popups([it] + subtree(its, i))]
    if not pops:
        return False
    inside = [j for j in range(pops[-1] + 1, pops[-1] + 1 + len(subtree(its, pops[-1])))
              if its[j].get('text') == 'No' and its[j].get('enabled', True)]
    if not inside:
        raise HarnessError(f'«{CLOSE_APP}» is open and has no enabled «No»')
    ctx.tap_item(its[inside[-1]])
    if not ctx.wait_for(lambda its: CLOSE_APP not in open_popups(its) or None, bound, step=0.5):
        raise HarnessError(f'«{CLOSE_APP}» still open {bound:.0f} s after its «No»')
    m = getattr(ctx, 'measure', None)
    if m is not None:
        m['close_app_dismissed'] = m.get('close_app_dismissed', 0) + 1
    return True


def tap_text(ctx, label, timeout=15, last=True):
    """taps the (last, i.e. topmost) visible enabled item whose text is `label`, waiting for it"""
    def ready(its):
        idx = [i for i in find(its, text=label) if its[i].get('enabled', True)]
        return idx or None
    idx = ctx.wait_for(ready, timeout)
    if not idx:
        raise HarnessError(f'no «{label}» to tap')
    its = ctx.tree()
    idx = [i for i in find(its, text=label) if its[i].get('enabled', True)]
    ctx.tap_item(its[idx[-1] if last else idx[0]])


def amount_field(its):
    """the bitcoin amount input of «Create Invoice»: the text field whose placeholder is «Amount» (measured on the
    device: the dialog's first field is «Message»)"""
    for i in find(its, text='Create Invoice'):
        for j in range(i, len(its)):
            c = its[j].get('class', '')
            if 'TextField' in c and (its[j].get('placeholderText') == 'Amount' or its[j].get('text') == 'Amount'
                                     or its[j].get('displayText') is not None and 'Amount' in str(its[j].get('placeholderText'))):
                return j
    return None


def create_ln_request(ctx, sat: int) -> str:
    """the app makes a Lightning request of `sat` and shows its page; returns the bolt11 read from the page"""
    ctx.ensure_home()
    tap_text(ctx, 'Receive')
    if not ctx.wait_for(lambda its: amount_field(its) is not None and find(its, text='Lightning'), 20):
        raise HarnessError('no «Create Invoice» dialog with an amount field after Receive')
    its = ctx.tree()
    ctx.tap_item(its[amount_field(its)])
    time.sleep(0.8)
    ctx.dev.input_text(str(sat))
    time.sleep(0.8)
    its = ctx.tree()
    got = (its[amount_field(its)].get('displayText') or its[amount_field(its)].get('text') or '').replace(' ', '')
    if android.norm(got).replace(' ', '') != str(sat):
        raise HarnessError(f'the amount field holds {got!r} after typing {sat}')
    ctx.dev.keyevent('4')                       # the keyboard down (Back closes the IME, not the dialog)
    time.sleep(1.0)
    tap_text(ctx, 'Lightning')
    qr = ctx.wait_for(lambda its: find(its, cls='M3QRImage') or None, 30)
    if not qr:
        raise HarnessError('no request page (QR) after Lightning')
    its = ctx.tree()
    ctx.tap_item(its[find(its, cls='M3QRImage')[0]])
    got = ctx.wait_for(lambda its: [t for t in texts(its) if _BOLT11.match(t)] or None, 10)
    if not got:
        raise HarnessError('the request page shows no bolt11 after a tap on its QR')
    return got[0].lower()


def leave(ctx):
    """the request page closed (Back: the page reason releases, D6), then the app left with HOME"""
    ctx.dev.keyevent('4')
    time.sleep(1.5)
    ctx.dev.keyevent('3')
    time.sleep(0.5)


def back_home(ctx, tries=4, settle=3.0):
    """Back until Home's on-chain part is on screen (a page pushed by a scenario closed), bounded. Before each Back the
    screen gets `settle` s to reach Home by itself — a page that closes itself (the invoice page after a broadcast) must
    not take a Back meant for it once it is gone: on Home, Back opens «Close Platurum?» (BR-467). A «Close Platurum?»
    on Home at the end — whoever opened it — is answered «No» (dismiss_close_app)"""
    for _ in range(tries):
        if ctx.wait_for(lambda its: find(its, name='homePartOnchain') or None, settle, step=0.5):
            break
        ctx.dev.keyevent('4')
        time.sleep(1.5)
    if not find(ctx.tree(), name='homePartOnchain'):
        raise HarnessError(f'Home not reached after {tries} × Back')
    dismiss_close_app(ctx)


def come_back(ctx):
    ctx.dev.shell(f'am start -n {ACTIVITY}', check=False)
    time.sleep(2)


def shade(ctx) -> list:
    return android.notifications(ctx.dev.shell('dumpsys notification --noredact', check=False), PKG)


def process(ctx) -> dict:
    return android.process_state(ctx.dev.shell(f'dumpsys activity processes {PKG}', check=False))


def device_ms(ctx) -> int:
    """the device's wall clock (N3: `date +%s`, second resolution suffices), in ms"""
    out = ctx.dev.shell('date +%s', check=False).strip()
    if not out.isdigit():
        raise HarnessError(f'the device clock: {out!r}')
    return int(out) * 1000


def wait_no_hold(ctx, bound=180):
    """E15: S7's outgoing hold ends only at a later tick (up to BUSY_WAIT_MAX_S 150 + SETTLE_AFTER_LATE_PAID_S 30)"""
    t0 = time.time()
    while time.time() - t0 < bound:
        if not [n for n in shade(ctx) if n['id'] == HOLD_ID]:
            return time.time() - t0
        time.sleep(3)
    raise HarnessError(f'a payment hold (notification {HOLD_ID}) still shown {bound} s before the request')


def pay_leftovers(ctx, keys_and_bolt11):
    """F12d: any request this scenario made that is still unpaid is paid by B now, the app in front — so no fresh
    request resumes a hold at the next boot (note_wallet) and the next run starts without a reason"""
    for bolt11 in keys_and_bolt11:
        try:
            ctx.stand.b.lnpay(bolt11, timeout=60)
        except Exception:
            pass
