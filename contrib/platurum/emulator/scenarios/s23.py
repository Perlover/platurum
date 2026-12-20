"""S23 restore-close-now-from-state (inventory §4 В, P1, row restore-close-now-from-state; BR-270, BR-296; track emu-restore,
plan v3 + v2 Р3, Р4): the node of a restored channel is silent; the person closes the channel from the saved state of the
newest backup file, and the wallet's part comes back.

Stand Ф6 + Ф7 (emutest/restore.py): the new phone imports copy A, then copy B («Add another backup») — two candidates of
every channel's state, B's one state further for each Ci (the old phone's payments). One Ci per run: the first whose
funding is unspent and whose daemon answers; its `remote_ctn` and `local_balance` read settled; the daemon stopped by RPC
and its silence proved (RPC and Lightning port refuse). Channels → the row with Ci's node id → the channel page, its
«Funding Outpoint» = f6.json's point (else a harness error) → «Close channel» → «Close now from the saved state» enabled
(≤ ENABLE_S; else a harness error carrying the dialog's reason — the path this track measures first) → the row → the
acknowledgement shown → the button «Close from the copy» read BEFORE the tick → tick → the button → the password → the
funding spent (≤ CLOSE_S) → one block → `remote_delay` blocks (the record's CSV, txbatcher.py:679) → our to_local spent
(≤ SWEEP_S) → one block.
Named checks:
  s23.chain.close ← fault s23-old-ctn [py] (lnworker.saved_state_top keeps the SMALLEST ctn: copy A wins): bitcoind — the
                    funding of Ci's channel is spent by the commitment whose txid is the one of copy B's state record (the
                    pinned decoder: sha256d of the record's commitment), that record's ctn is Ci's remote ctn read before
                    its stop, and that commitment's to_local (the output left once the two 330 sat anchors and Ci's own
                    balance are out) is spent by a confirmed transaction whose every output is W1's (safety.judge_close);
  s23.ack         ← fault s23-ack-free [qml] (CloseChannelDialog: the button does not wait for the acknowledgement): the
                    probe reads «Close from the copy» disabled while the acknowledgement is unticked.
Diagnostics: s23.channel (Ci, its funding point, how long its stop took, the CSV, the record's ctn and Ci's remote ctn);
s23.sent (the success message «Closing transaction sent…»); s23.import (the restore step's «found» line and how many
channel rows it lists after both imports).
"""
import time

from emutest import places, restore, safety
from emutest.device import HarnessError, find, subtree
from emutest.runner import Check
from emutest.stand import btc_to_sat, rpc

ID = 'S23'
TITLE = 'restore-close-now-from-state'
BOOTS = True
F7 = True
FAULTS = {'s23-old-ctn': 's23.chain.close', 's23-ack-free': 's23.ack'}
STIMULI = ()
ENABLE_S = 120
ACK_S = 60
CLOSE_S = 240
SWEEP_S = 240
BUTTON = 'Close from the copy'


def open_channel_page(ctx, e):
    """the Channels tab's row of Ci (an item whose text is exactly Ci's node id), then the page checked by its funding
    outpoint"""
    places.nav(ctx, 'Channels')
    row = ctx.wait_for(lambda its: [i for i in find(its, text=e['node'])] or None, 30)
    if not row:
        raise HarnessError(f'S23: no row of C{e["i"]} ({e["node"][:16]}…) in the Channels tab')
    its, i = places.visible(ctx, index_of=lambda its: find(its, text=e['node']))
    ctx.tap_item(its[i])
    if not ctx.wait_for(lambda its: find(its, text=e['channel_point']) or None, 20):
        raise HarnessError(f'S23: the channel page does not show the funding outpoint {e["channel_point"]}')


def close_from_copy(ctx) -> dict:
    """«Close channel» → the row enabled → chosen → the button read before the tick → tick → the button → the password"""
    places.tap_button(ctx, 'Close channel')
    got = ctx.wait_for(lambda its: [i for i in find(its, name='closeFromStateRow') if its[i].get('enabled')] or None,
                       ENABLE_S, step=2)
    if not got:
        its = ctx.tree()
        why = [its[i].get('text') for i in find(its, name='closeFromStateReason')]
        shown = bool(find(its, name='closeFromStateRow'))
        raise HarnessError(f'S23: «Close now from the saved state» not enabled in {ENABLE_S} s (shown: {shown}; '
                           f'reason: {why})')
    restore.tap_named(ctx, 'closeFromStateRow')
    if not ctx.wait_for(lambda its: find(its, name='closeFromStateAck') or None, 30):
        raise HarnessError('S23: no acknowledgement after the row was chosen')
    time.sleep(1)
    before = places.button_states(ctx.tree(), BUTTON)
    tick(ctx)
    places.tap_button(ctx, BUTTON)
    password(ctx)
    return {'before_tick': before}


def tick(ctx, bound=ACK_S):
    """the acknowledgement ticked, then the button enabled. Measured 13.12 (prove 5e903f9d7-20261213-144101, its baseline)
    and 20.12 (smoke 4c98a1479-20261220-090227 part 3): the button stayed disabled after the tick — the row's centre lay
    under the dialog's button bar (the Flickable ends where the bar begins), so the taps landed on the disabled button and
    the box never ticked (BR-578); restore.in_window now scrolls the row into its Flickable's own area before the tap.
    A tick read unticked is tapped again (≤ 3, `s23_ack_pressed_again`);
    a ticked box waits for the dialog's own re-check (every 5 s, CloseChannelDialog closeFromStateTimer) up to `bound`;
    the harness error names the box's state and the dialog's reason"""
    restore.tap_named(ctx, 'closeFromStateAck')
    t0, presses = time.time(), 1
    while time.time() - t0 < bound:
        time.sleep(1)
        its = ctx.tree()
        if places.button_states(its, BUTTON) == [True]:
            return
        box = [its[i].get('checked') for i in find(its, name='closeFromStateAck')]
        if box == [False] and presses < 3:
            ctx.measure['s23_ack_pressed_again'] = ctx.measure.get('s23_ack_pressed_again', 0) + 1
            restore.tap_named(ctx, 'closeFromStateAck')
            presses += 1
    its = ctx.tree()
    raise HarnessError(f'S23: «{BUTTON}» not enabled {bound} s after the acknowledgement (button '
                       f'{places.button_states(its, BUTTON)}, box {[its[i].get("checked") for i in find(its, name="closeFromStateAck")]}, '
                       f'reason {[its[i].get("text") for i in find(its, name="closeFromStateReason")]})')


def password(ctx):
    """the password dialog of auth_protect: its field (inside the popup that holds «Ok»), the digits, «Ok»"""
    def field(its):
        for i in find(its, text='Ok'):
            for a in range(i - 1, -1, -1):
                if 'QQuickPopupItem' in its[a].get('class', '') and its[a]['depth'] < its[i]['depth']:
                    sub = range(a + 1, a + 1 + len(subtree(its, a)))
                    f = [j for j in sub if 'TextField' in its[j].get('class', '')]
                    return f[0] if f else None
        return None
    if not ctx.wait_for(lambda its: field(its) is not None or None, 20):
        raise HarnessError('S23: no password dialog after «Close from the copy»')
    restore.type_into(ctx, 'the password dialog', field, ctx.stand.password, masked=True)
    places.tap_button(ctx, 'Ok')


def run(ctx):
    st = ctx.stand
    restore.new_phone(ctx)
    imp = restore.import_copies(ctx, ['a', 'b'])
    e = safety.choose_ci(st.f6, restore.funding_unspent, alive=restore.ci_alive(ctx))
    if e is None:
        raise HarnessError('S23: no Ф6 channel left with its funding unspent and its node alive')
    ci = st.c[e['i']]
    s = ci.settled()
    ci_remote, ci_local = s['remote_ctn'], int(s['local_balance'])
    ans = ctx.f7['b']['answer']
    rec = [x for x in ans['states'] if x['id'] == e['channel_id']]
    if len(rec) != 1 or not rec[0].get('txid'):
        raise HarnessError(f'S23: copy B holds no clean record of C{e["i"]} ({rec})')
    delay = int(ans['delays'][e['channel_id']])
    stopped = ci.stop(e['port'])
    open_channel_page(ctx, e)
    got = close_from_copy(ctx)
    ack_ok = got['before_tick'] == [False]
    ack = Check('s23.ack', ack_ok, '' if ack_ok else f'«{BUTTON}» enabled before the acknowledgement was ticked: '
                                                     f'{got["before_tick"]}')
    t0 = time.time()
    sp = None
    while sp is None and time.time() - t0 < CLOSE_S:
        sp = restore.spender(e['channel_point'])
        time.sleep(2)
    sent = bool(ctx.wait_for(lambda its: [i for i, it in enumerate(its)
                                          if (it.get('text') or '').startswith('Closing transaction sent')] or None, 5))
    read = {'spender_txid': sp, 'want_txid': rec[0]['txid'], 'record_ctn': rec[0]['ctn'], 'ci_remote_ctn': ci_remote,
            'sweep': None}
    if sp is not None and sp == rec[0]['txid']:
        # the sweep is read only of the newest copy's commitment: another one (an older copy's, under s23-old-ctn) is the
        # check's red already, and its outputs are not this copy's (Ci's balance there differs)
        restore.mine(1)
        tx = rpc('getrawtransaction', sp, True)
        outs = [(o['n'], btc_to_sat(o['value'])) for o in tx['vout']]
        n = safety.commitment_to_local(outs, ci_local)
        if n is None:
            raise HarnessError(f'S23: the published commitment has no single to_local (outputs {outs}, Ci {ci_local})')
        outpoint = f'{sp}:{n}'
        left = delay
        while left > 0:
            restore.mine(min(200, left))
            left -= min(200, left)
        t1 = time.time()
        while restore.spender(outpoint) is None and time.time() - t1 < SWEEP_S:
            time.sleep(3)
        restore.mine(1)
        read['sweep'] = restore.sweep_read(outpoint)
    ok, msg = safety.judge_close(read)
    close = Check('s23.chain.close', ok, msg)
    if not ok:
        close.evidence = ctx.save_evidence('s23-close', screenshot=False)
    return [close, ack,
            Check('s23.channel', True, f'C{e["i"]} at {e["channel_point"]}, stopped in {stopped} s; CSV {delay}; '
                                       f'record ctn {rec[0]["ctn"]}, Ci remote ctn {ci_remote}', diagnostic=True),
            Check('s23.sent', sent, 'the message «Closing transaction sent…»', diagnostic=True),
            Check('s23.import', True, f'{imp}', diagnostic=True)]
