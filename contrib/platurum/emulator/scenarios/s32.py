"""S32 close-local-force (inventory §4 В, P1, row close-local-force; BR-732, track emu-close): the peer is silent; the person
closes the channel by force. The channel's backup is offered first, then the question, then the wallet's own commitment goes
out, and after its delay the wallet's part comes back.

Stand Ф6: one Ci per run, its balance read settled, the wallet's own commitment and its CSV read from the place file by the
pinned decoder; Ci silent (closing.silence). «Close channel» → «Local Force-close» → «Close channel» → the share window «Save
channel backup and force close» → closed by Back → «Close Lightning channel?» Yes → the funding spent (≤ CLOSE_S) → a block →
the CSV's blocks → the wallet's output spent (≤ SWEEP_S) → a block.
Named checks:
  s32.saved_first ← fault s32-window-skipped [qml] (CloseChannelDialog closes a local force-close as any other way): the share
                    window with its QR code stands before the question, nothing in bitcoind while it stands, the question
                    comes once it is closed (closing.judge_saved_first). A question that never comes is this red, and the way
                    ends there: s32.swept is «missing»;
  s32.swept       ← fault s32-no-sweep [py] (a live channel takes nothing from its own commitment): bitcoind — the funding is
                    spent by the wallet's own commitment (its txid from the place file), and its to_local by a confirmed
                    transaction paying only W1, after the CSV, its fee not above the commitment's (closing.judge_returned).
Diagnostics: s32.message («Channel closed. You may need to wait at least N blocks…»), s32.channel.
"""
from emutest import closing, places, restore
from emutest.runner import Check

ID = 'S32'
TITLE = 'close-local-force'
FAULTS = {'s32-window-skipped': 's32.saved_first', 's32-no-sweep': 's32.swept'}
STIMULI = ()
CLOSE_S = 60
SWEEP_S = 180


def run(ctx):
    ctx.ensure_home()
    e, peer, s = closing.next_ci(ctx, ID)
    name = closing.fresh_place(ctx, e['channel_id'], s['remote_ctn'])
    want, csv = closing.own_commitment(ctx, name, e['channel_id'])
    closing.silence(peer, e['port'])
    try:
        closing.open_close_window(ctx, e)
        closing.press_method(ctx, closing.LOCAL)
        places.tap_button(ctx, closing.CLOSE)
        first = closing.save_window(ctx, e['channel_point'])
        ok, msg = closing.judge_saved_first(first)
        saved = Check('s32.saved_first', ok, msg)
        if not ok:
            saved.evidence = ctx.save_evidence('s32-saved-first')
        if not (first['question'] or first['question_after']):      # nothing to say Yes to: the red above, no harness error
            return [saved, Check('s32.swept', False, 'not reached: nobody asked whether to close', kind='missing')]
        closing.answer_yes(ctx)
        c = closing.wait_closing(e['channel_point'], CLOSE_S)
        told = closing.message(ctx, 'Channel closed', 20)
        closing.close_message(ctx)
        restore.mine(1)
        out = closing.paid_part(c, int(s['local_balance'])) if c and c['txid'] == want else None
        sweep = None
        if out:
            closing.mine_blocks(csv)
            sweep = closing.wait_swept(out, SWEEP_S)
        ok, msg = closing.judge_returned({'closing': c, 'want': want, 'sweep': sweep, 'capacity': e['capacity']}, 'the wallet\'s own')
        swept = Check('s32.swept', ok, msg)
        came = 'nothing came back' if not ok else '{1} of the wallet\'s part of {0} sat came to W1'.format(
            *closing.came_back({'closing': c, 'sweep': sweep, 'capacity': e['capacity']}))
        if not ok:
            swept.evidence = ctx.save_evidence('s32-swept', screenshot=False)
    finally:
        closing.wake_if_silent(peer, e['port'])
    closing.settle_home(ctx)
    return [saved, swept,
            Check('s32.message', bool(told) and f'at least {csv} blocks' in told, f'the message {told!r}', diagnostic=True),
            Check('s32.channel', True, f'C{e["i"]} at {e["channel_point"]}, silent; CSV {csv}; {came}', diagnostic=True)]
