"""S33 restore-file-request-close (inventory §4 В, P1, row restore-file-request-close; BR-259, BR-281, BR-302; BR-732, track
emu-close): a new phone with the seed and a backup file asks the nodes to close the channels, and the wallet's part of the
channel whose node answers comes back.

Stand Ф6 + Ф7 (emutest/restore.py): the old phone's copies kept once per session; the live node of the run — the first Ci whose
funding is unspent and whose daemon answers — read settled: its balance, its own next commitment; every other node of an open
channel, B too, silent (closing.silence). The new phone from the seed; on the restore step «Open a backup file» → DocumentsUI →
copy B → «Close N channels and get the funds back…» → «Request closing» → the sheet «… does not answer» of each silent node
answered «Later». Then a block, the wallet's output spent (≤ SWEEP_S), a block.
Named checks:
  s33.closed ← fault s33-nobody-asked [py] (the confirmed request takes an empty list): bitcoind — the live node's funding is
               spent by that node's own commitment, the fundings of the silent ones are unspent at the end of the run, and
               each silent node had its window (closing.judge_requested);
  s33.swept  ← fault s33-no-sweep [py] (a restored channel takes nothing from the node's commitment): bitcoind — the wallet's
               output of that commitment is spent by a confirmed transaction paying only W1, its fee not above the one of the
               commitment (closing.judge_returned).
Diagnostics: s33.import (the page's title and button), s33.windows (their titles), s33.channel.
"""
from emutest import closing, restore, safety
from emutest.device import HarnessError
from emutest.runner import Check

ID = 'S33'
TITLE = 'restore-file-request-close'
BOOTS = True
F7 = True
FAULTS = {'s33-nobody-asked': 's33.closed', 's33-no-sweep': 's33.swept'}
STIMULI = ()
CLOSE_S = 30
SWEEP_S = 120


def run(ctx):
    st = ctx.stand
    closing.wake_all(st)
    restore.old_phone(ctx)
    e = safety.choose_ci(st.f6, restore.funding_unspent, alive=restore.ci_alive(ctx))
    if e is None:
        raise HarnessError('S33: no Ф6 channel left with its funding unspent and its node alive')
    peer = st.c[e['i']]
    peer_sat = int(peer.settled()['local_balance'])
    want = closing.commitment(peer, e['channel_point'])
    restore.new_phone(ctx)
    others = closing.open_nodes(st, but=e['i'])
    try:
        for n in others:
            closing.silence_if_alive(n)
        got = closing.request_from_file(ctx, 'b', len(others))
        c = closing.wait_closing(e['channel_point'], CLOSE_S)
        restore.mine(1)
        out = closing.paid_part(c, peer_sat) if c and c['txid'] == want else None
        sweep = closing.wait_swept(out, SWEEP_S) if out else None
        read = {'closing': c, 'want': want, 'windows': [node for node, _title in got['windows']], 'nodes': [n['node'] for n in others],
                'silent': {n['label']: restore.spender(n['point']) for n in others}}
    finally:
        closing.wake_all(st)
    ok, msg = closing.judge_requested(read)
    closed = Check('s33.closed', ok, msg)
    ok, msg = closing.judge_returned({'closing': c, 'want': want, 'sweep': sweep, 'capacity': e['capacity']}, 'the live peer\'s')
    swept = Check('s33.swept', ok, msg)
    came = 'nothing came back' if not ok else '{1} of the wallet\'s part of {0} sat came to W1'.format(
        *closing.came_back({'closing': c, 'sweep': sweep, 'capacity': e['capacity']}))
    for check in (closed, swept):
        if not check.ok:
            check.evidence = ctx.save_evidence(check.id.replace('.', '-'))
    return [closed, swept,
            Check('s33.import', True, f'{got["title"]}; {got["button"]}', diagnostic=True),
            Check('s33.windows', True, f'{sorted(title for _node, title in got["windows"])}, the last {got["seconds"]} s after the request', diagnostic=True),
            Check('s33.channel', True, f'C{e["i"]} at {e["channel_point"]} live; silent {[n["label"] for n in others]}; {came}',
                  diagnostic=True)]
