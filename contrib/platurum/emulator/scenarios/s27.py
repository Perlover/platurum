"""S27 label-kept (BR-654 + BR-657, track labels plan v2 Р6 + E2 of the first check, E1 of the second): a label is never
lost — set on a transaction, typed and left open, typed in the payment window, carried by «Bump fee» — and an in-memory
change is written when the app leaves the screen.

Stand Ф0 (W1's on-chain coins; the stand quiet between the steps of s27.leave: no block, no payment). Labels are made per
run (digits only — see run(); a nonce: a run never finds the label of an earlier one). «Process ends» is `am force-stop` of the
app IN FRONT (ctx.boot: no lifecycle callback, as a task removed from Recents or an update), then a start and the unlock.
Steps and named checks:
  s27.leave — ConfirmTx («Confirm Payment», opened by a `bitcoin:` intent) → Options → «Use multiple change addresses»
              flipped (QEWallet.multipleChange: in memory only) → the dialog and the page closed; no `saved <path>` line
              of the app's log for QUIET_S s (the premise: nothing else writes) → HOME → a `saved` line awaited (≤ SAVED_S
              s) → force-stop → open → the option is the flipped value ← fault s27-no-leave-writer [py] (the writes of
              WalletFilesOnLeave removed, its signal kept);
  s27.label — (after s27.send and s27.bump below, run first) History → the newest single on-chain row (the payment's
              replacement; a channel's group row shows its group's label, never one set on its tx) → ✎ → the label typed → ✓ →
              the row shows it → force-stop at once → open → a
              History row with that label ← fault s27-no-write [py] (set_label's write removed);
  s27.typed — the same row → ✎ → another label typed, NO ✓ → HOME → a `saved` line awaited → force-stop → open → the
              typed label in History ← fault s27-no-left-signal [py] (AppController.leftScreen not emitted);
  s27.send  — `bitcoin:<payee>?amount=…&label=<uri label>` → Pay... → ConfirmTx: the field prefilled with the URI's label
              (diagnostic s27.send.prefill) → cleared, the run's label typed → Pay... → Yes → bitcoind's mempool gains one
              tx → the window's «Transaction sent» → «Close» (BR-665) → force-stop at once → open → a History row with
              the typed label ← fault s27-no-send-label [py] (the finalizer sets no label);
  s27.amount_label — (BR-669, track send-outcome) `bitcoin:<payee>` with no amount → the amount screen: the sats typed
              into its first field, the run's label into «Label (optional)» (invoiceLabelField) → Pay... → the window's
              field holds it (diagnostic s27.amount_label.carried) → Pay... → Yes → one new tx in the mempool →
              «Transaction sent» → «Close» → force-stop → open → a History row with that label
              ← fault s27-no-page-label [qml] (payOnchain prefills the window with the URI's label only);
  s27.saved_label — (BR-673, track label-saved) `bitcoin:<payee>?message=<the run's description>` (no amount) → the
              amount screen: the sats typed, the run's label into «Label (optional)» → «Save» → «Saved Invoices» →
              force-stop → open → Home's «Send» pressed and held → «Saved Invoices» → the row with the run's description
              → the invoice's page: «Label (optional)» shown holding the label (check s27.saved_label.reopened) → Pay...
              → the window's field holds it (check s27.saved_label.window) → Pay... → Yes → one new tx in the mempool →
              «Close» → force-stop → open → a History row with that label
              ← fault s27-no-saved-label [qml] («Save» keeps '': all three red);
              ← fault s27-no-saved-field [qml] (the reopened page shows no field: only .reopened red — the window still
              gets the kept label through bip21Label, so the History row cannot measure the field);
  s27.bump  — that row → «Bump fee...» → Ok → «Sign and send…» Yes → bitcoind's mempool: the payment replaced by a new
              txid → force-stop → open → the row with the label is the NEW txid («Transaction ID» on its page)
              ← fault s27-no-carry [py] (carry_label_to_replacement returns at once: BOTH transfers — the page's and the
              core's — removed; each single one is falsified by the desktop cells b1/b2 and q2).
Under s27-no-write, s27.typed and s27.leave stay green (the leave writer writes) and s27.send may stay green (the write
after the server reports the payment may carry the label first — a race); only s27.label is that fault's check.
Expected values: the run's own labels, the option's value flipped by the run, bitcoind's txids.
Diagnostics: ✓→`saved` and HOME→`saved` in ms (the device's clock against the log's UTC stamps), the replaced txid.
"""
import random
import re
import time
from datetime import datetime, timezone
from decimal import Decimal

from emutest import places
from emutest.away import back_home, tap_text
from emutest.device import PKG, HarnessError, find, subtree
from emutest.runner import Check
from emutest.stand import rpc

ID = 'S27'
TITLE = 'label-kept'
FAULTS = {'s27-no-leave-writer': 's27.leave', 's27-no-write': 's27.label', 's27-no-left-signal': 's27.typed',
          's27-no-send-label': 's27.send', 's27-no-carry': 's27.bump', 's27-no-page-label': 's27.amount_label',
          's27-no-saved-label': 's27.saved_label', 's27-no-saved-field': 's27.saved_label.reopened'}
STIMULI = ()
SEND_BTC = Decimal('0.0003')
TYPED_SAT = '30000'              # the amount typed on the amount screen (the stand's unit: sat)
SAVED_SAT = '32000'              # the amount typed before «Save» (s27.saved_label)
SAVED_S = 15
QUIET_S = 6
WAIT_TX_S = 45
_SAVED = re.compile(r'^(\d{8}T\d{6}\.\d{6})Z \| +INFO \| storage\.WalletStorage \| saved ')


def mine(n=1):
    rpc('generatetoaddress', n, rpc('getnewaddress', wallet='miner'))


def device_now(ctx):
    out = ctx.dev.shell('date -u +%Y%m%dT%H%M%S.%N', check=False).strip()
    try:
        return datetime.strptime(out[:22], '%Y%m%dT%H%M%S.%f').replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def saved_at(lines):
    for line in lines:
        m = _SAVED.match(line)
        if m:
            return datetime.strptime(m.group(1), '%Y%m%dT%H%M%S.%f').replace(tzinfo=timezone.utc)
    return None


def wait_saved(ctx, sizes, bound):
    t0 = time.time()
    while time.time() - t0 < bound:
        at = saved_at(ctx.dev.app_log_since(sizes))
        if at:
            return at
        time.sleep(0.5)
    return None


def ms(a, b):
    return None if a is None or b is None else round((b - a).total_seconds() * 1000)


def field_value(its, name):
    """what the field `name` shows: its editor's displayText (Gboard keeps typed letters as its composing text: `text`
    stays empty until they are committed — measured by track emu-restore, restore.py), else its text"""
    idx = find(its, name=name)
    if not idx:
        return None
    for x in [its[idx[0]]] + subtree(its, idx[0]):
        if 'displayText' in x:
            return x.get('displayText') or x.get('text') or ''
    return ''  # the probe lists no editor of an empty field (measured, smoke 1295fc5e9-…-164605: the placeholder alone)


def type_into(ctx, name, text, tap_first=False):
    """the field `name` emptied (Ctrl+A, Delete, End, Delete — as restore.py), `text` typed through adb; read back by its
    displayText. The run's texts are digits, which Gboard commits at once: no composing word is left at ✓ / HOME / Pay,
    so check-2 E5 (`Qt.inputMethod.commit()` before each save) is NOT measured by S27 — falsifier: a label typed by
    Gboard key taps, left composing, then ✓ / Pay (review B PROOF-3 of round 1)"""
    for attempt in range(3):
        its = ctx.tree()
        idx = find(its, name=name)
        if not idx:
            raise HarnessError(f'S27: no field {name}')
        if attempt or tap_first:
            ctx.tap_item(its[idx[0]])
            time.sleep(0.8)
        ctx.dev.shell('input keycombination 113 29', check=False)      # CTRL+A
        ctx.dev.keyevent('67')
        ctx.dev.keyevent('123')
        ctx.dev.shell('input keyevent ' + ' '.join(['67'] * 30))
        if ctx.wait_for(lambda its: field_value(its, name) == '' or None, 5, step=0.5):
            ctx.dev.input_text(text)
            if ctx.wait_for(lambda its: field_value(its, name) == text or None, 8, step=0.5):
                ctx.measure.setdefault('s27_retyped', 0)
                ctx.measure['s27_retyped'] += attempt
                return
    raise HarnessError(f'S27: the field {name} never held exactly the typed text (shows {field_value(ctx.tree(), name)!r})')


def history_rows(ctx):
    places.nav(ctx, 'History')
    if not ctx.wait_for(lambda its: find(its, cls='M3HistoryDelegate') or None, 30):
        raise HarnessError('S27: no History rows')
    return ctx.tree()


def row_with(its, label):
    return [i for i in find(its, cls='M3HistoryDelegate')
            if label in [x.get('text') for x in subtree(its, i)]]


def wait_row(ctx, label, bound=30):
    places.nav(ctx, 'History')
    return ctx.wait_for(lambda its: row_with(its, label) or None, bound)


_GROUPS = ('Open channel', 'Close channel')


def onchain_rows(its):
    """the History rows wholly on screen (below the top bar, above the navigation bar) of single on-chain transactions (no
    «Lightning · …» line: an unconfirmed tx's row has no «On-chain · …» either — measured, smoke 282128cdb-…-180912) —
    not a channel's group row: a group shows its group's label, never its transaction's (wallet.get_full_history,
    qetransactionlistmodel.updateTxLabel; measured, smoke 7fc6ea243-…-174243: a label set on «Open channel …» kept the
    row's text)"""
    bottom = its[0]['rect'][3] - 80
    return [i for i in find(its, cls='M3HistoryDelegate')
            if its[i]['rect'][1] >= 64 and its[i]['rect'][1] + its[i]['rect'][3] <= bottom
            and not any((x.get('text') or '').startswith(('Lightning',) + _GROUPS) for x in subtree(its, i))]


def open_row(ctx, label=None):
    """the row labelled `label`, or (None) the first on-chain row on screen"""
    its = history_rows(ctx)
    rows = onchain_rows(its) if label is None else row_with(its, label)
    if not rows:
        raise HarnessError(f'S27: no History row {label or "of an on-chain tx on screen"}')
    ctx.tap_item(its[rows[0]])
    if not ctx.wait_for(lambda its: find(its, name='txLabelEditOpen') or None, 20):
        raise HarnessError('S27: the transaction page (its ✎) did not open')


def open_confirm(ctx, uri):
    ctx.dev.shell(f"am start -a android.intent.action.VIEW -d '{uri}' {PKG}")
    if not ctx.wait_for(lambda its: find(its, text='Pay...') or None, 30):
        raise HarnessError('S27: no invoice page with «Pay...» after the intent')
    tap_text(ctx, 'Pay...')
    if not ctx.wait_for(lambda its: find(its, text='Confirm Payment') and find(its, text='Fee') or None, 20):
        raise HarnessError('S27: no ConfirmTx dialog after Pay...')


def multiple_change(ctx):
    tap_text(ctx, 'Options')
    got = ctx.wait_for(lambda its: find(its, text='Use multiple change addresses') or None, 10)
    if not got:
        raise HarnessError('S27: no «Use multiple change addresses» under Options')
    its = ctx.tree()
    i = got[0]
    return its, i, bool(its[i].get('checked'))


def step_leave(ctx, payee, diag):
    open_confirm(ctx, f'bitcoin:{payee}?amount=0.0001')
    its, i, was = multiple_change(ctx)
    ctx.tap_item(its[i])
    if not ctx.wait_for(lambda its: [j for j in find(its, text='Use multiple change addresses')
                                     if bool(its[j].get('checked')) != was] or None, 10):
        raise HarnessError('S27: the option did not flip')
    back_home(ctx)
    sizes = ctx.dev.app_log_sizes()
    time.sleep(QUIET_S)
    quiet = saved_at(ctx.dev.app_log_since(sizes)) is None
    t_home = device_now(ctx)
    ctx.dev.keyevent('3')
    at = wait_saved(ctx, sizes, SAVED_S)
    diag['home_to_saved_ms'] = ms(t_home, at)
    ctx.boot()
    open_confirm(ctx, f'bitcoin:{payee}?amount=0.0001')
    its, i, now = multiple_change(ctx)
    ok = quiet and now == (not was)
    ctx.tap_item(its[i])                         # back as it was (written by the next leave)
    time.sleep(1.0)
    back_home(ctx)
    return Check('s27.leave', ok, '' if ok else (
        f'a write before Home (the stand not quiet)' if not quiet else
        f'expected the option «Use multiple change addresses» {not was} after Home and a force-stop; it is {now}'))


def step_label(ctx, label, diag):
    open_row(ctx)
    tap_text_name(ctx, 'txLabelEditOpen')
    type_into(ctx, 'txLabelEdit', label)
    sizes = ctx.dev.app_log_sizes()
    t_tap = device_now(ctx)
    tap_text_name(ctx, 'txLabelSave')
    if not ctx.wait_for(lambda its: find(its, text=label) and not find(its, name='txLabelEdit') or None, 10, step=0.3):
        raise HarnessError('S27: the label row does not show the saved label')
    ctx.boot()                                   # force-stop with the app in front
    diag['check_to_saved_ms'] = ms(t_tap, saved_at(ctx.dev.app_log_since(sizes)))
    ok = bool(wait_row(ctx, label))
    return Check('s27.label', ok, '' if ok else f'no History row labelled {label} after ✓ and a force-stop')


def step_typed(ctx, label, diag):
    open_row(ctx)
    tap_text_name(ctx, 'txLabelEditOpen')
    type_into(ctx, 'txLabelEdit', label)
    sizes = ctx.dev.app_log_sizes()
    t_home = device_now(ctx)
    ctx.dev.keyevent('3')                        # HOME with the field open, no ✓
    at = wait_saved(ctx, sizes, SAVED_S)
    diag['typed_home_to_saved_ms'] = ms(t_home, at)
    ctx.boot()
    ok = bool(wait_row(ctx, label))
    return Check('s27.typed', ok, '' if ok else f'no History row labelled {label} after typing, HOME and a force-stop')


def step_send(ctx, payee, uri_label, label, checks):
    before = set(rpc('getrawmempool'))
    open_confirm(ctx, f'bitcoin:{payee}?amount={SEND_BTC}&label={uri_label}')
    shown = field_value(ctx.tree(), 'confirmTxLabelField')
    checks.append(Check('s27.send.prefill', uri_label == shown, '' if uri_label == shown else
                        f'the label field does not show the URI\'s label: {shown}', diagnostic=True))
    type_into(ctx, 'confirmTxLabelField', label, tap_first=True)
    ctx.dev.keyevent('4')                        # the keyboard down (places.py: it may cover the dialog's Pay...)
    time.sleep(1.0)
    if field_value(ctx.tree(), 'confirmTxLabelField') != label:
        raise HarnessError('S27: the label field lost the typed label when the keyboard went down')
    tap_text(ctx, 'Pay...')
    tap_text(ctx, 'Yes')                         # «Sign and send on-chain transaction?»
    t0 = time.time()
    new = []
    while time.time() - t0 < WAIT_TX_S and not new:
        new = [t for t in rpc('getrawmempool') if t not in before]
        time.sleep(1)
    if len(new) != 1:
        raise HarnessError(f'S27: expected one new tx in the mempool after Pay; got {len(new)}')
    close_outcome(ctx)
    ctx.boot()
    ok = bool(wait_row(ctx, label))
    checks.append(Check('s27.send', ok, '' if ok else f'no History row labelled {label} after the payment and a '
                                                      f'force-stop'))
    return new[0], ok


def close_outcome(ctx):
    """BR-665: the payment window shows «Transaction sent» and «Close» (S6 measures it); «Close»"""
    if ctx.wait_for(lambda its: find(its, text='Transaction sent') or None, 20):
        tap_text(ctx, 'Close')


def step_amount_label(ctx, payee, label, checks):
    before = set(rpc('getrawmempool'))
    ctx.dev.shell(f"am start -a android.intent.action.VIEW -d 'bitcoin:{payee}' {PKG}")
    if not ctx.wait_for(lambda its: find(its, name='invoiceLabelField') and find(its, text='Pay...') or None, 30):
        raise HarnessError('S27: no amount screen with «Label (optional)» after the intent without an amount')
    its = ctx.tree()
    fields = [i for i, it in enumerate(its) if 'TextField' in it.get('class', '') and it.get('opacity', 1) > 0.01]
    if not fields:
        raise HarnessError('S27: no amount field on the amount screen')
    ctx.tap_item(its[fields[0]])                 # the first field of the page: the sat field of the amount pair
    time.sleep(0.8)
    ctx.dev.input_text(TYPED_SAT)
    time.sleep(0.8)
    ctx.dev.keyevent('4')                        # the keyboard down
    time.sleep(1.0)
    type_into(ctx, 'invoiceLabelField', label, tap_first=True)
    ctx.dev.keyevent('4')
    time.sleep(1.0)
    tap_text(ctx, 'Pay...')
    if not ctx.wait_for(lambda its: find(its, text='Confirm Payment') and find(its, text='Fee') or None, 20):
        raise HarnessError('S27: no ConfirmTx dialog after Pay... on the amount screen')
    shown = field_value(ctx.tree(), 'confirmTxLabelField')
    checks.append(Check('s27.amount_label.carried', shown == label, '' if shown == label else
                        f'the window field shows {shown!r}', diagnostic=True))
    tap_text(ctx, 'Pay...')
    tap_text(ctx, 'Yes')                         # «Sign and send on-chain transaction?»
    t0 = time.time()
    new = []
    while time.time() - t0 < WAIT_TX_S and not new:
        new = [t for t in rpc('getrawmempool') if t not in before]
        time.sleep(1)
    if len(new) != 1:
        raise HarnessError(f'S27: expected one new tx in the mempool after Pay on the amount screen; got {len(new)}')
    close_outcome(ctx)
    ctx.boot()
    ok = bool(wait_row(ctx, label))
    checks.append(Check('s27.amount_label', ok, '' if ok else f'no History row labelled {label} after the label was '
                                                              f'typed on the amount screen, the payment and a force-stop'))


def amount_and_label(ctx, sat, label):
    """the amount screen: the sats typed into its first field, `label` into «Label (optional)», the keyboard down"""
    its = ctx.tree()
    fields = [i for i, it in enumerate(its) if 'TextField' in it.get('class', '') and it.get('opacity', 1) > 0.01]
    if not fields:
        raise HarnessError('S27: no amount field on the amount screen')
    ctx.tap_item(its[fields[0]])                 # the first field of the page: the sat field of the amount pair
    time.sleep(0.8)
    ctx.dev.input_text(sat)
    time.sleep(0.8)
    ctx.dev.keyevent('4')                        # the keyboard down
    time.sleep(1.0)
    type_into(ctx, 'invoiceLabelField', label, tap_first=True)
    ctx.dev.keyevent('4')
    time.sleep(1.0)


def open_saved(ctx, description):
    """Home's «Send» pressed and held (HomeTab: the list of saved invoices) → the row with `description`"""
    ctx.ensure_home()
    places.nav(ctx, 'Wallet')
    its = ctx.tree()
    send = find(its, name='homeSend')
    if not send:
        raise HarnessError('S27: no homeSend on Home')
    x, y, w, h = its[send[0]]['rect']
    px, py = ctx.mapper.physical(x + w / 2, y + h / 2)
    ctx.dev.shell(f'input swipe {int(px)} {int(py)} {int(px)} {int(py)} 1500')
    rows = ctx.wait_for(lambda its: [i for i in find(its, cls='M3InvoiceDelegate')
                                     if description in [x.get('text') for x in subtree(its, i)]] or None, 20)
    if not rows:
        raise HarnessError(f'S27: no row {description} in «Saved Invoices» after a press and hold of «Send»')
    ctx.tap_item(ctx.tree()[rows[0]])
    if not ctx.wait_for(lambda its: find(its, text='Pay...') or None, 20):
        raise HarnessError('S27: the saved invoice did not open (no «Pay...»)')
    time.sleep(1.0)


def step_saved_label(ctx, payee, description, label, checks):
    """BR-673 (track label-saved): the label typed on the amount screen survives «Save», a force-stop, the invoice
    opened from the list, and reaches the window and the transaction"""
    before = set(rpc('getrawmempool'))
    ctx.dev.shell(f"am start -a android.intent.action.VIEW -d 'bitcoin:{payee}?message={description}' {PKG}")
    if not ctx.wait_for(lambda its: find(its, name='invoiceLabelField') and find(its, text='Save') or None, 30):
        raise HarnessError('S27: no amount screen with «Label (optional)» and «Save» after the intent without an amount')
    amount_and_label(ctx, SAVED_SAT, label)
    tap_text(ctx, 'Save')
    if not ctx.wait_for(lambda its: find(its, cls='M3InvoiceDelegate') or None, 20):
        raise HarnessError('S27: «Saved Invoices» did not open after «Save»')
    ctx.boot()                                   # force-stop between «Save» and opening the invoice (acceptance 2)
    open_saved(ctx, description)
    shown = field_value(ctx.tree(), 'invoiceLabelField')
    checks.append(Check('s27.saved_label.reopened', shown == label, '' if shown == label else
                        f'the reopened invoice\'s «Label (optional)» shows {shown!r} (None: not shown)'))
    tap_text(ctx, 'Pay...')
    if not ctx.wait_for(lambda its: find(its, text='Confirm Payment') and find(its, text='Fee') or None, 20):
        raise HarnessError('S27: no ConfirmTx dialog after Pay... on the saved invoice')
    window = field_value(ctx.tree(), 'confirmTxLabelField')
    checks.append(Check('s27.saved_label.window', window == label, '' if window == label else
                        f'the window\'s label field shows {window!r}'))
    tap_text(ctx, 'Pay...')
    tap_text(ctx, 'Yes')                         # «Sign and send on-chain transaction?»
    t0 = time.time()
    new = []
    while time.time() - t0 < WAIT_TX_S and not new:
        new = [t for t in rpc('getrawmempool') if t not in before]
        time.sleep(1)
    if len(new) != 1:
        raise HarnessError(f'S27: expected one new tx in the mempool after paying the saved invoice; got {len(new)}')
    close_outcome(ctx)
    ctx.boot()
    ok = bool(wait_row(ctx, label))
    checks.append(Check('s27.saved_label', ok, '' if ok else f'no History row labelled {label} after the label was '
                                                             f'typed, «Save», a force-stop, the invoice opened from the '
                                                             f'list, the payment and a force-stop'))


def step_bump(ctx, label, old_txid, checks, diag):
    open_row(ctx, label)
    tap_text(ctx, 'Bump fee...')
    if not ctx.wait_for(lambda its: find(its, text='Bump Fee') or None, 15):
        raise HarnessError('S27: no «Bump Fee» dialog')
    # the dialog opens at the config's rate, not above the old one (measured, smoke 587cb5a1d-…-172429: 5 sat/vB against
    # 5.7, «Ok» disabled): a manual rate of 20 sat/vB (the field's validator wants the dot: ^[0-9]*\.[0-9]?$)
    tap_text(ctx, 'Manual')
    rate = ctx.wait_for(lambda its: [i for i in find(its, text='Rate') if 'Placeholder' in its[i].get('class', '')]
                        or None, 10)
    if not rate:
        raise HarnessError('S27: no manual «Rate» field in «Bump Fee»')
    ctx.tap_item(ctx.tree()[rate[0]])
    time.sleep(0.8)
    ctx.dev.shell('input keycombination 113 29', check=False)
    ctx.dev.keyevent('67')
    ctx.dev.shell("input text '20.0'")
    time.sleep(0.8)
    ctx.dev.keyevent('4')                        # the keyboard down
    if not ctx.wait_for(lambda its: [i for i in find(its, text='Ok') if its[i].get('enabled', True)] or None, 15):
        raise HarnessError('S27: «Ok» of «Bump Fee» stays disabled at the manual rate')
    tap_text(ctx, 'Ok')
    tap_text(ctx, 'Yes')                         # «Sign and send on-chain transaction?»
    t0 = time.time()
    new = None
    while time.time() - t0 < WAIT_TX_S:
        pool = rpc('getrawmempool')
        if old_txid not in pool:
            news = [t for t in pool if t != old_txid]
            if news:
                new = news[-1] if len(news) == 1 else None
                break
        time.sleep(1)
    if not new:
        raise HarnessError('S27: the payment was not replaced in the mempool by one new tx')
    diag['replaced'] = [old_txid[:8], new[:8]]
    time.sleep(3)                                # the app hears of the replacement from its server
    ctx.boot()
    ok = False
    got = None
    for _ in range(6):                           # the replacement may reach the app's history after the start
        if wait_row(ctx, label, 10):
            open_row(ctx, label)
            got = [x for x in (it.get('text') for it in ctx.tree()) if x in (new, old_txid)]
            back_home(ctx)
            if new in got:
                ok = True
                break
        time.sleep(3)
    checks.append(Check('s27.bump', ok, '' if ok else f'the label {label} is not on the replacing tx {new[:8]} after '
                                                      f'«Bump fee» and a force-stop (the row with it showed {got})'))


def tap_text_name(ctx, name, timeout=10):
    got = ctx.wait_for(lambda its: [i for i in find(its, name=name) if its[i].get('enabled', True)] or None, timeout)
    if not got:
        raise HarnessError(f'S27: no {name} to tap')
    its = ctx.tree()
    ctx.tap_item(its[[i for i in find(its, name=name) if its[i].get('enabled', True)][0]])


def run(ctx):
    # digits only: `adb input text` letters reach Gboard scrambled (BR-59; measured again here, smoke fe581e765-…-170638:
    # «zqt74724» shown as «74z724qt»), digits arrive whole (V3, places.type_mixed)
    nonce = '%06d' % random.randrange(1000000)
    diag = {}
    checks = []
    ctx.ensure_home()
    if rpc('getrawmempool'):
        mine()
        time.sleep(5)
    payee = rpc('getnewaddress', wallet='miner')
    checks.append(step_leave(ctx, payee, diag))
    # the payment first: its transaction (then its replacement) is the newest single on-chain row, at the top of
    # History — the row the label steps take
    txid, sent = step_send(ctx, payee, '73' + nonce, '74' + nonce, checks)
    if sent:
        step_bump(ctx, '74' + nonce, txid, checks, diag)
    else:
        checks.append(Check('s27.bump', False, 'not reached: the payment has no label', kind='missing'))
    step_amount_label(ctx, payee, '75' + nonce, checks)
    # an address of its own: the payments above went to `payee`, and an on-chain invoice to an address already paid that
    # much reads as paid / under way (measured, smoke 35287d8fc-20261220-195152: «Payment in progress...», no field)
    step_saved_label(ctx, rpc('getnewaddress', wallet='miner'), '77' + nonce, '76' + nonce, checks)
    checks.append(step_label(ctx, '71' + nonce, diag))
    checks.append(step_typed(ctx, '72' + nonce, diag))
    mine()
    time.sleep(3)
    back_home(ctx)
    checks.append(Check('s27.timings', True, ' '.join(f'{k}={v}' for k, v in sorted(diag.items())), diagnostic=True))
    return checks
