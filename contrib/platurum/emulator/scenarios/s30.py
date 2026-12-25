"""S30 close-cooperative (inventory §4 В, P1, row close-cooperative; BR-732, track emu-close): the person closes a channel by
agreement and the wallet's balance of it comes back on-chain at once.

Stand Ф6: one Ci per run (closing.next_ci: its funding unspent, its node alive, its connection with the app GOOD), its two
balances read settled. Channels → the row with Ci's node id → the page, its «Funding Outpoint» = f6.json's point → «Close
channel» → «Cooperative close» → «Close channel» → «Close Lightning channel?» Yes → the funding spent (≤ CLOSE_S) → a block.
Named check:
  s30.chain.close ← fault s30-force-instead [py] (the page's «cooperative» goes to the core's force-close): bitcoind — the
                    funding is spent by a confirmed transaction with exactly two outputs, both plain key-hash ones, no
                    anchor, no CSV output, locktime 0: Ci's balance to an address that is not W1's, W1's balance less the
                    fee to W1 (`w1watch`); the fee not above the one of the commitment Ci held (closing.judge_cooperative).
Diagnostics: s30.message («Channel closed»: the page says it of any way that did not raise — under the fault too, so no
fault of the closing can turn it red); s30.default (the window's rows as it opened).
"""
from emutest import closing, places, restore
from emutest.runner import Check
from emutest.stand import rpc

ID = 'S30'
TITLE = 'close-cooperative'
FAULTS = {'s30-force-instead': 's30.chain.close'}
STIMULI = ()
CLOSE_S = 60


def run(ctx):
    ctx.ensure_home()
    e, peer, s = closing.next_ci(ctx, ID)
    fee_max = closing.commitment_fee(peer, e)
    closing.open_close_window(ctx, e)
    before = closing.methods(ctx.tree())
    closing.press_method(ctx, closing.COOP)
    places.tap_button(ctx, closing.CLOSE)
    closing.answer_yes(ctx)
    c = closing.wait_closing(e['channel_point'], CLOSE_S)
    told = closing.message(ctx, 'Channel closed', 20)
    restore.mine(1)
    read = {'closing': c, 'capacity': e['capacity'], 'peer_sat': int(s['local_balance']), 'w1_sat': int(s['remote_balance']),
            'fee_max': fee_max, 'confirmed': bool(c) and bool(rpc('getrawtransaction', c['txid'], True).get('confirmations'))}
    ok, msg = closing.judge_cooperative(read)
    check = Check('s30.chain.close', ok, msg)
    if not ok:
        check.evidence = ctx.save_evidence('s30-close')
    closing.close_message(ctx)
    closing.settle_home(ctx)
    return [check,
            Check('s30.message', told == 'Channel closed', f'the message {told!r}', diagnostic=True),
            Check('s30.default', True, f'C{e["i"]} at {e["channel_point"]}; the window opened with {before}; {c}',
                  diagnostic=True)]
